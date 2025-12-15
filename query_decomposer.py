"""
Query Decomposer Module

This module handles query decomposition, LLM prompt rewriting, and results integration.
"""

import json
from typing import Optional, List, Dict, Any
from decimal import Decimal
import google.generativeai as genai
from google.generativeai.types import GenerationConfig

from .config import MODEL_NAME, FEDERATED_SCHEMA, DECOMPOSITION_JSON_SCHEMA, DecimalEncoder
from .db_executor import DBExecutor
from .entity_matcher import EntityMatcher
from .query_cache import get_decomposition_cache, get_llm_cache


class QueryDecomposer:
    """
    Core class that orchestrates the query federation pipeline:
    1. Query decomposition (structured vs unstructured)
    2. SQL execution
    3. LLM prompt rewriting
    4. Results integration
    """
    
    def __init__(self):
        self.client = genai.GenerativeModel(MODEL_NAME)
        self.federated_schema = FEDERATED_SCHEMA 
        # Initialize the REAL DB Executor
        self.db_executor = DBExecutor() 

    def _build_decomposition_prompt(self, query: str) -> str:
        """Build the prompt for LLM query decomposition."""
        return f"""
You are a Federated Query Decomposer for a book database system. Analyze the user's query and decompose it into structured (SQL) and unstructured (LLM) components.

**Database Schema:**
{self.federated_schema}

**CRITICAL DECOMPOSITION RULES:**

1. **Classification (READ CAREFULLY):**
   - **PURELY_STRUCTURED**: Query asks ONLY for data that exists in the database tables (e.g., "List books by X", "Find average rating", "What is the price")
   - **PURELY_UNSTRUCTURED**: Query asks ONLY for general knowledge with NO database data needed (e.g., "What is the history of...", "Tell me about the author's life")
   - **FEDERATED**: Query asks for BOTH database facts AND general knowledge/context/explanation. Examples:
     * "What is the average rating for X and why is X famous?" → FEDERATED (rating = SQL, why famous = LLM)
     * "Compare ratings for X and explain their literary influence" → FEDERATED (ratings = SQL, influence = LLM)
     * "What is the price and tell me about the author" → FEDERATED (price = SQL, about author = LLM)
     * "What is the average rating and Amazon price for books by J.K. Rowling?" → Could be FEDERATED if context needed, but if just asking for numbers = PURELY_STRUCTURED

2. **SQL Query Generation:**
   - Generate valid SQL for structured parts
   - Use exact table names: 'book_details', 'book', 'author', 'book_author', etc.
   - Join on 'title' column between Amazon and Goodreads
   - Return null ONLY if PURELY_UNSTRUCTURED

3. **LLM Query Extraction (CRITICAL - READ THIS CAREFULLY):**
   - **For FEDERATED queries**: You MUST extract the general knowledge/context/explanation part that SQL cannot answer
   - **Key indicators of FEDERATED queries:**
     * Contains words like: "why", "how", "explain", "tell me about", "what is the history", "context", "background"
     * Asks for explanations, comparisons with context, or additional information beyond raw data
   - **Examples:**
     * "What is the average rating for J.K. Rowling and why is her pen name famous?" 
       → SQL: "SELECT AVG(average_rating) FROM..."
       → LLM: "Why is J.K. Rowling's pen name 'Robert Galbraith' famous?"
     * "Compare ratings for Dickens and explain his literary influence"
       → SQL: "SELECT ratings FROM..."
       → LLM: "Explain Charles Dickens' literary influence and historical significance"
     * "What is the price for books by X and tell me about the author"
       → SQL: "SELECT price FROM..."
       → LLM: "Tell me about the author X, their background, and notable works"
   - **For PURELY_STRUCTURED**: Return null (no general knowledge needed)
   - **For PURELY_UNSTRUCTURED**: Return the full query (no SQL needed)

4. **Entity Extraction (REQUIRED):**
   - key_entity: Primary entity name (author, book, publisher, genre)
   - entity_type: AUTHOR, BOOK, GENRE, PUBLISHER, or NONE
   - data_interest: List of data points requested (e.g., ['rating', 'price', 'birthplace'])

**IMPORTANT:** For FEDERATED queries, you MUST provide BOTH sql_query AND llm_query. Do not return null for llm_query if the query asks for general knowledge.

**User Query:** "{query}"

Output ONLY valid JSON matching the schema.
"""

    def decompose_query(self, query: str) -> dict:
        """Calls Gemini to decompose the query using JSON schema guidance."""
        # Check cache first
        cache = get_decomposition_cache()
        cached_result = cache.get(query, "decomposition")
        if cached_result:
            return cached_result
        
        prompt = self._build_decomposition_prompt(query)
        
        try:
            config = GenerationConfig(
                response_mime_type="application/json",
                response_schema=DECOMPOSITION_JSON_SCHEMA,
                temperature=0.0,  # Lower temperature for more consistent results
                top_p=0.95,
                top_k=40
            )
            
            response = self.client.generate_content(
                contents=prompt,
                generation_config=config 
            )
            
            result = json.loads(response.text)
            
            # Post-processing validation: Fix common issues
            if result.get("classification") == "FEDERATED":
                # Ensure FEDERATED queries have both components
                if not result.get("sql_query") or result.get("sql_query", "").strip().lower() in ('null', 'none'):
                    result["sql_query"] = None
                    result["classification"] = "PURELY_UNSTRUCTURED"
                elif not result.get("llm_query") or result.get("llm_query", "").strip().lower() in ('null', 'none'):
                    # Try to extract LLM part from original query
                    # If SQL exists but LLM is null, it might be PURELY_STRUCTURED
                    result["classification"] = "PURELY_STRUCTURED"
                    result["llm_query"] = None
            
            # Cache the result
            cache.set(query, result, "decomposition")
            
            return result
            
        except genai.APIError as e:
            return {"classification": "ERROR", "error": f"Gemini API Error: {e}", "sql_query": None, "llm_query": query}
        except json.JSONDecodeError as e:
            # Handle cases where the LLM might not return perfect JSON
            return {"classification": "ERROR", "error": f"Failed to parse JSON from LLM: {e}. Raw Text: {response.text[:150]}...", "sql_query": None, "llm_query": query}
        except Exception as e:
            return {"classification": "ERROR", "error": f"General Error: {e}", "sql_query": None, "llm_query": query}

    def rewrite_llm_prompt(self, original_llm_query: str, sql_results: Optional[List[Dict[str, Any]]]) -> str:
        """
        Rewrites the LLM prompt to include context/data from the structured query results 
        (if it was a FEDERATED query) to provide a richer final answer.
        Enhanced with entity matching context.
        """
        if sql_results and original_llm_query and original_llm_query.strip().lower() != 'null':
            # Convert SQL results into a readable string format
            structured_data_context = json.dumps(sql_results, indent=2, cls=DecimalEncoder)
            
            # Extract key entities from SQL results for better context
            key_entities = []
            if sql_results and not sql_results[0].get('error'):
                for row in sql_results[:5]:  # Limit to first 5 rows for context
                    if isinstance(row, dict):
                        # Extract titles, authors, publishers
                        for key in ['title', 'author', 'author_name', 'publisher', 'publisher_name']:
                            if key in row and row[key]:
                                key_entities.append(f"{key}: {row[key]}")
            
            entities_context = "\n".join(key_entities[:10]) if key_entities else "No specific entities extracted."
            
            rewritten_prompt = f"""
            Based on the following structured data from the federated book database:
            ---
            {structured_data_context}
            ---
            
            **Key Entities Identified:**
            {entities_context}
            
            The structured data provides factual metrics (like average rating, price, ratings count). 
            Please use this data to help answer the user's original general knowledge query: 
            '{original_llm_query}'. 
            
            **Instructions:**
            1. **Integrate the structured data seamlessly and naturally** into your final comprehensive answer.
            2. When mentioning books, authors, or publishers from the structured data, use the exact names/values provided.
            3. For the general knowledge part, use Google Search results to provide context, background, or explanations.
            4. Ensure the final answer combines both structured facts and general knowledge in a coherent narrative.
            """
            return rewritten_prompt.strip()
            
        elif original_llm_query and original_llm_query.strip().lower() != 'null':
            # PURELY_UNSTRUCTURED query
            return original_llm_query
        else:
            return ""

    def generate_llm_answer(self, llm_query: str) -> str:
        """Generates the final answer for the unstructured part."""
        if not llm_query: 
            return "No unstructured query provided."
        
        # Check cache first
        cache = get_llm_cache()
        cached_answer = cache.get(llm_query, "llm_answer")
        if cached_answer:
            return cached_answer
            
        try:
            config = GenerationConfig(
                temperature=0.3,  # Lower temperature for faster, more focused responses
                top_p=0.9,
                top_k=40
            ) 
            response = self.client.generate_content(llm_query, generation_config=config)
            answer = response.text
            
            # Cache the answer
            cache.set(llm_query, answer, "llm_answer")
            
            return answer
        except genai.APIError as e:
            return f"Error generating LLM answer: Gemini API Error: {e}"
        except Exception as e:
            return f"Error generating LLM answer: {e}"

    def integrate_results(self, classification: str, sql_results: Optional[List[Dict[str, Any]]], llm_answer: str) -> str:
        """
        Combines the structured (SQL) and unstructured (LLM) results into one final answer.
        Enhanced with entity matching to verify integration quality.
        """
        final_response = ""
        entity_matcher = EntityMatcher()
        
        if sql_results:
            final_response += "## 📊 Structured Data (Federated DB Result)\n"
            
            # Create a Streamlit-friendly markdown table
            if sql_results and sql_results[0] is not None and not sql_results[0].get('error'):
                headers = list(sql_results[0].keys())
                
                table = "| " + " | ".join(headers) + " |\n"
                table += "| " + " | ".join(["---"] * len(headers)) + " |\n"
                
                for row in sql_results:
                    # Format values for readability
                    formatted_row = []
                    for v in row.values():
                        # Handle Decimal types
                        if isinstance(v, (int, float, Decimal)): 
                            formatted_row.append(f"{v:,.2f}" if v > 100 or "." in str(v) else str(v))
                        else:
                            formatted_row.append(str(v))
                    table += "| " + " | ".join(formatted_row) + " |\n"
                    
                final_response += table
                final_response += "\n"
                
                # Perform entity matching for FEDERATED queries
                if classification == "FEDERATED" and llm_answer:
                    entity_match_info = entity_matcher.match_entities_in_results(sql_results, llm_answer)
                    if entity_match_info.get("matched_entities"):
                        final_response += f"\n**Entity Matching:** {len(entity_match_info['matched_entities'])} entities from structured data were referenced in the LLM answer.\n\n"
        
        # Add the unstructured/integrated answer
        if classification == "PURELY_STRUCTURED":
             final_response += "\n*The query was purely structural and answered completely by the database.*\n"
        elif classification == "PURELY_UNSTRUCTURED":
            final_response += f"## 💬 Unstructured Answer (LLM)\n{llm_answer}"
        elif classification == "FEDERATED":
            final_response += f"## 🧠 Integrated Final Answer\n"
            final_response += llm_answer
            
        return final_response

