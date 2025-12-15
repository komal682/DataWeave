"""
Flask Web UI Module

This module contains the Flask-based web interface for the federated query system.
"""

import json
import re
import sys
import os
from datetime import datetime
from typing import Dict, Any
from flask import Flask, render_template, request, jsonify, send_file
from io import BytesIO

# Handle both relative and absolute imports
try:
    from .config import API_KEY, FDW_DB_URL, DecimalEncoder
    from .query_decomposer import QueryDecomposer
except ImportError:
    # If relative imports fail, try absolute imports
    # Add parent directory to path if not already there
    current_dir = os.path.dirname(os.path.abspath(__file__))
    parent_dir = os.path.dirname(current_dir)
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)
    # Try importing from federation_project package
    try:
        from federation_project.config import API_KEY, FDW_DB_URL, DecimalEncoder
        from federation_project.query_decomposer import QueryDecomposer
    except ImportError:
        # Last resort: try importing from same directory
        from config import API_KEY, FDW_DB_URL, DecimalEncoder
        from query_decomposer import QueryDecomposer


# Global analyzer instance (cached)
_analyzer = None

def get_analyzer():
    """Initialize and cache the QueryDecomposer instance."""
    global _analyzer
    if _analyzer is None:
        _analyzer = QueryDecomposer()
    return _analyzer


def process_single_query(analyzer: QueryDecomposer, user_query: str, show_details: bool = True) -> Dict[str, Any]:
    """
    Process a single query through the full federation pipeline.
    Returns a dictionary with all results.
    """
    # --- Step 1: Analysis Execution (Decomposition - Task 2.a) ---
    result = analyzer.decompose_query(user_query)
    
    classification = result.get('classification', 'ERROR')
    sql_query = result.get('sql_query')
    original_llm_query = result.get('llm_query')

    sql_results = None
    final_llm_answer = "N/A"
    sql_executed = False
    llm_executed = False

    # --- Step 2: Database Federation & Execution (Task 2.b.a) ---
    if sql_query and sql_query.strip().lower() not in ('null', 'none'):
        # TASK 3 INNOVATION: Extract structured context from LLM result
        structured_context = {
            "key_entity": result.get("key_entity"),
            "entity_type": result.get("entity_type"),
            "data_interest": result.get("data_interest", [])
        }
        
        # Fallback to heuristic if LLM didn't provide structured hints
        if not structured_context.get("key_entity"):
            # Try to extract an author_name heuristically from the LLM query
            m = re.search(r'by\s+([A-Z][\w\.\' -]+)', user_query)
            if m:
                structured_context["author_name"] = m.group(1).strip()
                structured_context["entity_type"] = "AUTHOR"
                structured_context["key_entity"] = structured_context["author_name"]
        
        # Use the adaptive fallback-enabled executor with LLM-guided context
        fallback_response = analyzer.db_executor.execute_sql_with_fallbacks(
            sql_query, 
            context=structured_context if structured_context.get("key_entity") else None
        )
        sql_results = fallback_response.get("results")
        if sql_results and not (isinstance(sql_results, list) and sql_results and sql_results[0].get("error")):
            sql_executed = True
        else:
            # Store error info in result
            result['sql_error'] = {
                "used_sql": fallback_response.get("used_sql"),
                "fallbacks_tried": fallback_response.get("fallbacks_tried"),
                "diagnostics": fallback_response.get("diagnostics"),
                "confidence": fallback_response.get("confidence"),
                "failure_classification": fallback_response.get("diagnostics", {}).get("failure_classification")
            }
    else:
        sql_results = None

    # --- Step 3: LLM Prompt Rewriting & Execution (Task 2.b.b & c) ---
    if original_llm_query and original_llm_query.strip().lower() not in ('null', 'none'):
        rewritten_prompt = analyzer.rewrite_llm_prompt(original_llm_query, sql_results)
        final_llm_answer = analyzer.generate_llm_answer(rewritten_prompt)
        llm_executed = True
    else:
        final_llm_answer = "No unstructured component to answer."

    # --- Step 4: Results Integration (Task 2.b.c) ---
    integrated_response = analyzer.integrate_results(classification, sql_results, final_llm_answer)
    
    return {
        "classification": classification,
        "sql_query": sql_query,
        "llm_query": original_llm_query,
        "sql_results": sql_results,
        "llm_answer": final_llm_answer,
        "integrated_response": integrated_response,
        "sql_executed": sql_executed,
        "llm_executed": llm_executed,
        "decomposition": result,
        "fallback_info": fallback_response.get("diagnostics", {}) if sql_query else {}
    }


def create_app():
    """Create and configure the Flask application."""
    import os
    template_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'templates')
    static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static')
    app = Flask(__name__, template_folder=template_dir, static_folder=static_dir)
    app.config['SECRET_KEY'] = 'your-secret-key-here'  # Change in production
    
    @app.route('/')
    def index():
        """Main page."""
        return render_template('index.html')
    
    @app.route('/api/process-query', methods=['POST'])
    def process_query():
        """API endpoint to process a single query."""
        try:
            data = request.get_json()
            user_query = data.get('query', '').strip()
            
            if not user_query:
                return jsonify({"error": "Query is required"}), 400
            
            analyzer = get_analyzer()
            result = process_single_query(analyzer, user_query, show_details=True)
            
            return jsonify(result)
        except Exception as e:
            return jsonify({"error": str(e)}), 500
    
    @app.route('/api/process-batch', methods=['POST'])
    def process_batch():
        """API endpoint to process batch queries."""
        try:
            data = request.get_json()
            queries = data.get('queries', [])
            
            if not queries or len(queries) < 5:
                return jsonify({"error": "Please provide 5 queries"}), 400
            
            queries = queries[:5]  # Limit to 5
            analyzer = get_analyzer()
            
            all_results = []
            for idx, query in enumerate(queries, 1):
                result = process_single_query(analyzer, query.strip(), show_details=False)
                all_results.append({
                    "query_num": idx,
                    "query": query,
                    "result": result
                })
            
            # Create summary
            summary = []
            for res in all_results:
                result = res["result"]
                summary.append({
                    "Query #": res["query_num"],
                    "Classification": result.get("classification", "ERROR"),
                    "SQL Executed": "✅" if result.get("sql_executed") else "❌",
                    "LLM Executed": "✅" if result.get("llm_executed") else "❌",
                    "Status": "✅ Success" if result.get("classification") != "ERROR" else "❌ Error"
                })
            
            return jsonify({
                "batch_results": all_results,
                "summary": summary,
                "timestamp": datetime.now().isoformat(),
                "total_queries": len(all_results)
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500
    
    @app.route('/api/download-results', methods=['POST'])
    def download_results():
        """Download batch results as JSON."""
        try:
            data = request.get_json()
            export_data = data.get('results', {})
            
            json_str = json.dumps(export_data, indent=2, cls=DecimalEncoder)
            filename = f"federation_batch_results_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
            
            return send_file(
                BytesIO(json_str.encode('utf-8')),
                mimetype='application/json',
                as_attachment=True,
                download_name=filename
            )
        except Exception as e:
            return jsonify({"error": str(e)}), 500
    
    return app

