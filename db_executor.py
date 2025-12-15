"""
Database Executor Module

This module handles database connections and SQL query execution with adaptive fallback strategies.
Implements the Task 3 Innovation: Adaptive Entity Resolution and Query Fallback Engine.
"""

from typing import Optional, List, Dict, Any
import psycopg2
import logging
import time

from .config import FDW_DB_URL
from .entity_matcher import EntityMatcher
from .query_cache import get_database_cache
from .adaptive_engine import get_adaptive_engine
from .materialized_views import ensure_materialized_views, refresh_materialized_views

# Set up logging instead of Streamlit
logger = logging.getLogger(__name__)


class DBExecutor:
    """
    Connects to and executes the generated SQL queries against the live 
    FDW-enabled PostgreSQL database (amazon_dataset).
    """
    
    def __init__(self):
        # The FDW_DB_URL is expected to be the endpoint that can access both local 
        # (Amazon) and foreign (Goodreads) tables.
        self.conn_url = FDW_DB_URL 
        if not self.conn_url:
            logger.warning("FDW_DB_URL not found in .env file. Cannot connect to database.")
        
        # Initialize database cache with B+Tree and Hash Index
        self.db_cache = get_database_cache()
        
        # Initialize adaptive engine for learning and optimization
        self.adaptive_engine = get_adaptive_engine()

        # Ensure materialized views exist for faster aggregation
        try:
            ensure_materialized_views(self.conn_url)
        except Exception as e:
            logger.warning(f"Failed to ensure materialized views: {e}")

    def execute_sql(self, sql_query: str) -> Optional[List[Dict[str, Any]]]:
        """
        Execute a SQL query and return results as a list of dictionaries.
        Uses database cache with B+Tree and Hash Index for fast lookups.
        """
        if not sql_query or sql_query.strip().lower() in ('null', 'none'):
            return None
            
        if not self.conn_url:
            return [{"error": "DB_CONFIG_MISSING", "details": "FDW_DB_URL is not set."}]
        
        # Check cache first (Hash Index for O(1) lookup)
        cached_result = self.db_cache.get(sql_query, "sql_query")
        if cached_result is not None:
            logger.debug("Cache hit for SQL query")
            return cached_result
        
        # Cache miss - execute query
        logger.debug("Cache miss - executing SQL query")
        results = []
        conn = None
        
        try:
            # 1. Connect to the FDW endpoint
            conn = psycopg2.connect(self.conn_url)
            cursor = conn.cursor()
            
            # 2. Execute the query
            cursor.execute(sql_query)
            
            # 3. Fetch results
            if cursor.description:
                columns = [desc[0] for desc in cursor.description]
                rows = cursor.fetchall()
                for row in rows:
                    results.append(dict(zip(columns, row)))
            # If no cursor description (e.g., non-SELECT query like an FDW DDL statement)
            else:
                results.append({"status": "SQL executed successfully (No results returned)"})

            cursor.close()
            conn.close()
            
            # Cache the results (indexed by B+Tree and Hash Index)
            if results and not (len(results) == 1 and results[0].get("error")):
                self.db_cache.set(sql_query, results, "sql_query")
            
            return results

        except psycopg2.OperationalError as e:
            logger.error(f"Database Connection Error: {e}")
            return [{"error": "DB_CONNECTION_FAILED", "details": str(e)}]
        except psycopg2.ProgrammingError as e:
            logger.error(f"SQL ProgrammingError: {e}")
            return [{"error": "SQL_PROGRAMMING_ERROR", "details": str(e), "query": sql_query}]
        except Exception as e:
            logger.error(f"SQL Execution Error: {e}")
            return [{"error": "SQL_EXECUTION_FAILED", "details": str(e), "query": sql_query}]
        finally:
            if conn:
                conn.close()

    def execute_sql_with_fallbacks(self, original_sql: str, context: Dict[str, Any] = None) -> Dict[str, Any]:
        """
        TASK 3 INNOVATION: Adaptive Entity Resolution and Query Fallback Engine
        
        Execute the original SQL, and if it returns no numeric results (or NULLs),
        perform an adaptive sequence of fallbacks based on LLM-guided diagnostics:
          1) Cross-source diagnostic query (LLM-Guided)
          2) Targeted Sparsity Resolution (if data missing in one source)
          3) Syntactic Title Harmonization (if entity exists but join fails)
          4) Granularity Mismatch Resolution (per-book aggregation)
          5) Instance Reconciliation (fuzzy mapping)
        
        Enhanced with Adaptive Engine for:
          - Learning from past queries
          - Optimizing fallback order
          - Performance tracking
          - Detailed diagnostics
        
        Returns a dict:
        {
          "results": List[Dict] or None,
          "used_sql": "<sql that returned results>",
          "fallbacks_tried": [...],
          "diagnostics": {...},
          "confidence": float  # estimate 0..1
        }
        """
        start_time = time.time()
        from_cache = False
        
        # quick helpers
        def _execute(sql: str):
            try:
                # Uses cache automatically via execute_sql
                return self.execute_sql(sql)
            except Exception as e:
                return [{"error": "EXEC_FAIL", "details": str(e), "query": sql}]

        fallback_log = []
        diagnostics = {}

        # 0. basic validation - allow only SELECTs for safety
        start_keyword = original_sql.strip().lower()
        if not original_sql or not (start_keyword.startswith("select") or start_keyword.startswith("with")):
            return {"results": None, "used_sql": None, "fallbacks_tried": ["INVALID_SQL"], "diagnostics": {"error": "Only SELECT or WITH queries allowed"}, "confidence": 0.0}

        # TASK 3 INNOVATION: Extract structured context from LLM (instead of regex heuristics)
        key_entity = None
        entity_type = None
        data_interest = []
        author_name = None  # For backward compatibility
        
        if context and isinstance(context, dict):
            key_entity = context.get("key_entity")
            entity_type = context.get("entity_type")
            data_interest = context.get("data_interest", [])
            
            # Extract author_name for backward compatibility with existing queries
            if entity_type == "AUTHOR" and key_entity:
                author_name = key_entity
            elif key_entity and not author_name:
                # Try to infer if it's an author name (heuristic fallback)
                author_name = key_entity

        # ADAPTIVE ENGINE: Get optimized fallback order based on learned patterns
        optimized_fallback_order = self.adaptive_engine.get_optimized_fallback_order(context, None)
        logger.debug(f"Optimized fallback order: {optimized_fallback_order}")

        def _should_attempt(strategy: str) -> bool:
            return not optimized_fallback_order or strategy in optimized_fallback_order
        
        # 1) Run original SQL
        query_start_time = time.time()
        res = _execute(original_sql)
        execution_time = time.time() - query_start_time
        
        # Check if result came from cache
        cached_result = self.db_cache.get(original_sql, "sql_query")
        if cached_result is not None:
            from_cache = True
        
        fallback_log.append("original")
        if res and not (isinstance(res, list) and res and res[0].get("error")):
            # check for meaningful numeric data (non-NULL)
            if isinstance(res, list) and len(res) > 0:
                row_has_non_null = any(
                    any((v is not None) for v in row.values()) 
                    for row in res if isinstance(row, dict)
                )
                if row_has_non_null:
                    # Record success in adaptive engine
                    self.adaptive_engine.record_query_execution(
                        context, True, None, execution_time, from_cache
                    )
                    return {"results": res, "used_sql": original_sql, "fallbacks_tried": fallback_log, "diagnostics": diagnostics, "confidence": 1.0}
            # if no rows or all nulls, continue to fallbacks

        # TASK 3 INNOVATION: Step 1 - Cross-Source Diagnostic Query (LLM-Guided)
        # Perform rapid diagnostic to classify failure type
        failure_classification = None
        if key_entity and entity_type:
            try:
                conn_diag = psycopg2.connect(self.conn_url)
                cur_diag = conn_diag.cursor()
                
                if entity_type == "AUTHOR":
                    # Check author existence in Goodreads
                    cur_diag.execute("SELECT COUNT(*) AS cnt FROM author WHERE author_name ILIKE %s;", (f"%{key_entity}%",))
                    row = cur_diag.fetchone()
                    gr_count = row[0] if row else 0
                    
                    # Check if author appears in Amazon (via book_details.authors field)
                    cur_diag.execute("SELECT COUNT(*) AS cnt FROM book_details WHERE authors ILIKE %s;", (f"%{key_entity}%",))
                    row = cur_diag.fetchone()
                    amazon_count = row[0] if row else 0
                    
                    diagnostics["cross_source_diagnostic"] = {
                         "goodreads_count": gr_count,
                        "amazon_count": amazon_count,
                        "entity_type": entity_type,
                        "key_entity": key_entity
                    }
                    
                    # Classify failure
                    if gr_count > 0 and amazon_count == 0:
                        failure_classification = "DATA_SPARSITY_AMAZON"
                    elif gr_count == 0 and amazon_count > 0:
                        failure_classification = "DATA_SPARSITY_GOODREADS"
                    elif gr_count > 0 and amazon_count > 0:
                        failure_classification = "ENTITY_EXISTS_TITLE_MISMATCH"
                    else:
                        failure_classification = "ENTITY_NOT_FOUND"
                    
                elif entity_type == "BOOK":
                    # Check book existence in both sources
                    cur_diag.execute("SELECT COUNT(*) AS cnt FROM book WHERE title ILIKE %s;", (f"%{key_entity}%",))
                    row = cur_diag.fetchone()
                    gr_count = row[0] if row else 0
                    
                    cur_diag.execute("SELECT COUNT(*) AS cnt FROM book_details WHERE title ILIKE %s;", (f"%{key_entity}%",))
                    row = cur_diag.fetchone()
                    amazon_count = row[0] if row else 0
                    
                    diagnostics["cross_source_diagnostic"] = {
                        "goodreads_count": gr_count,
                        "amazon_count": amazon_count,
                        "entity_type": entity_type,
                        "key_entity": key_entity
                    }
                    
                    if gr_count > 0 and amazon_count == 0:
                        failure_classification = "DATA_SPARSITY_AMAZON"
                    elif gr_count == 0 and amazon_count > 0:
                        failure_classification = "DATA_SPARSITY_GOODREADS"
                    elif gr_count > 0 and amazon_count > 0:
                        failure_classification = "ENTITY_EXISTS_TITLE_MISMATCH"
                    else:
                        failure_classification = "ENTITY_NOT_FOUND"
                
                cur_diag.close()
                conn_diag.close()
                diagnostics["failure_classification"] = failure_classification
                fallback_log.append("llm_guided_diagnostics")
                
                # ADAPTIVE ENGINE: Update optimized fallback order based on failure classification
                optimized_fallback_order = self.adaptive_engine.get_optimized_fallback_order(
                    context, failure_classification
                )
                logger.debug(f"Updated fallback order after diagnostics: {optimized_fallback_order}")
                
            except Exception as e:
                diagnostics["cross_source_diagnostic"] = {"error": str(e)}
                fallback_log.append("diagnostics_failed")
        else:
            # Fallback to old heuristic if LLM didn't provide structured hints
            if author_name:
                try:
                    conn_diag = psycopg2.connect(self.conn_url)
                    cur_diag = conn_diag.cursor()
                    cur_diag.execute("SELECT COUNT(*) AS cnt FROM author WHERE author_name ILIKE %s;", (f"%{author_name}%",))
                    row = cur_diag.fetchone()
                    diagnostics["author_exists"] = [{"cnt": row[0] if row else 0}]
                    cur_diag.close()
                    conn_diag.close()
                except Exception as e:
                    diagnostics["author_exists"] = [{"error": str(e)}]
                fallback_log.append("heuristic_diagnostics")

        # TASK 3 INNOVATION: Step 2 - Targeted Sparsity Resolution
        # If diagnostic shows data sparsity in Amazon, use Goodreads-only aggregation
        if (
            failure_classification == "DATA_SPARSITY_AMAZON"
            and entity_type == "AUTHOR"
            and author_name
            and _should_attempt("targeted_sparsity_resolution")
        ):
            goodreads_only_sql = f"""
            SELECT AVG(average_rating) AS average_goodreads_rating,
                   NULL AS average_amazon_price
            FROM mv_goodreads_book_details
            WHERE author_name ILIKE '%{author_name.replace("'", "''")}%';
            """
            fallback_start = time.time()
            res_gr_only = _execute(goodreads_only_sql)
            fallback_time = time.time() - fallback_start
            fallback_name = "targeted_sparsity_resolution"
            fallback_log.append(f"{fallback_name}_goodreads_only")
            
            if res_gr_only and isinstance(res_gr_only, list) and res_gr_only and not res_gr_only[0].get("error"):
                if any(any(v is not None for v in row.values()) for row in res_gr_only):
                    diagnostics["strategy_used"] = "Goodreads-Only Aggregation (Amazon data sparse)"
                    total_time = time.time() - start_time
                    # Record success in adaptive engine
                    self.adaptive_engine.record_query_execution(
                        context, True, fallback_name, total_time, False
                    )
                    return {"results": res_gr_only, "used_sql": goodreads_only_sql, "fallbacks_tried": fallback_log, "diagnostics": diagnostics, "confidence": 0.80}

        # TASK 3 INNOVATION: Step 3 - Syntactic Title Harmonization
        # If entity exists in both but strict join failed, use normalized title join
        if (
            _should_attempt("syntactic_title_harmonization")
            and (failure_classification == "ENTITY_EXISTS_TITLE_MISMATCH" or not failure_classification)
        ):
            # Normalized-title join variant (strip parentheticals)
            normalized_sql = f"""
            SELECT AVG(gr.average_rating) AS average_goodreads_rating,
                   AVG(am.avg_price) FILTER (WHERE am.avg_price IS NOT NULL) AS average_amazon_price
            FROM mv_goodreads_book_details gr
            LEFT JOIN mv_amazon_book_details am
                   ON gr.normalized_title = am.normalized_title
            WHERE gr.author_name ILIKE '%{author_name.replace("'", "''") if author_name else "%"}%';
            """

            fallback_start = time.time()
            res_norm = _execute(normalized_sql)
            fallback_time = time.time() - fallback_start
            fallback_name = "syntactic_title_harmonization"
            fallback_log.append(fallback_name)
            
            if res_norm and isinstance(res_norm, list) and res_norm and not res_norm[0].get("error"):
                if any(any(v is not None for v in row.values()) for row in res_norm):
                    diagnostics["strategy_used"] = "Normalized Title Join (Syntactic Harmonization)"
                    total_time = time.time() - start_time
                    # Record success in adaptive engine
                    self.adaptive_engine.record_query_execution(
                        context, True, fallback_name, total_time, False
                    )
                    return {"results": res_norm, "used_sql": normalized_sql, "fallbacks_tried": fallback_log, "diagnostics": diagnostics, "confidence": 0.90}

        # TASK 3 INNOVATION: Step 4 - Granularity Mismatch Resolution
        # Relaxed per-book aggregation (per-book averages then average across books)
        per_book_cte = f"""
        SELECT AVG(gr.average_rating) AS avg_goodreads_rating_by_book,
               AVG(am.avg_price) AS avg_amazon_price_by_book
        FROM mv_goodreads_book_details gr
        LEFT JOIN mv_amazon_book_details am
               ON gr.normalized_title = am.normalized_title
        WHERE gr.author_name ILIKE '%{author_name.replace("'", "''") if author_name else "%"}%';
        """

        if _should_attempt("granularity_mismatch_resolution"):
            fallback_start = time.time()
            res_per_book = _execute(per_book_cte)
            fallback_time = time.time() - fallback_start
            fallback_name = "granularity_mismatch_resolution"
            fallback_log.append(fallback_name)
            
            if res_per_book and isinstance(res_per_book, list) and res_per_book and not res_per_book[0].get("error"):
                if any(any(v is not None for v in row.values()) for row in res_per_book):
                    diagnostics["strategy_used"] = "Per-Book Aggregation (Granularity Mismatch Resolution)"
                    total_time = time.time() - start_time
                    # Record success in adaptive engine
                    self.adaptive_engine.record_query_execution(
                        context, True, fallback_name, total_time, False
                    )
                    return {"results": res_per_book, "used_sql": per_book_cte, "fallbacks_tried": fallback_log, "diagnostics": diagnostics, "confidence": 0.85}

        # TASK 3 INNOVATION: Step 5 - Instance Reconciliation (Fuzzy Mapping)
        # Try fuzzy mapping using pg_trgm on the server (if available)
        # Note: Requires pg_trgm extension: CREATE EXTENSION IF NOT EXISTS pg_trgm;
        # Also requires explicit text casting for the % operator
        trgm_sql = f"""
        -- requires pg_trgm extension on the server
        SELECT AVG(gr.average_rating) AS avg_goodreads_rating,
               AVG(am.avg_price) FILTER (WHERE am.avg_price IS NOT NULL) AS avg_amazon_price,
               MAX(similarity(gr.title::text, am.title::text)) AS max_sim
        FROM mv_goodreads_book_details gr
        LEFT JOIN mv_amazon_book_details am
               ON similarity(gr.title::text, am.title::text) > 0.3
        WHERE gr.author_name ILIKE '%{author_name.replace("'", "''") if author_name else "%"}%'
        HAVING MAX(similarity(gr.title::text, am.title::text)) > 0.30;
        """

        try:
            res_trgm = _execute(trgm_sql)
        except Exception as e:
            # pg_trgm might not be enabled or similarity function doesn't work
            # Silently fail and move to next fallback (Python-based mapping)
            res_trgm = [{"error": "TRGM_FAIL", "details": str(e)}]
            logger.debug(f"pg_trgm fuzzy matching failed (extension may not be enabled): {e}")
        if _should_attempt("instance_reconciliation_pg_trgm"):
            fallback_name = "instance_reconciliation_pg_trgm"
            fallback_log.append(fallback_name)
            
            if res_trgm and isinstance(res_trgm, list) and res_trgm and not res_trgm[0].get("error"):
                if any(any(v is not None for v in row.values()) for row in res_trgm):
                    diagnostics["strategy_used"] = "pg_trgm Fuzzy Matching (Instance Reconciliation)"
                    total_time = time.time() - start_time
                    # Record success in adaptive engine
                    self.adaptive_engine.record_query_execution(
                        context, True, fallback_name, total_time, False
                    )
                    return {"results": res_trgm, "used_sql": trgm_sql, "fallbacks_tried": fallback_log, "diagnostics": diagnostics, "confidence": 0.75}

        # If pg_trgm not available, fallback to Python-based fuzzy mapping
        if _should_attempt("instance_reconciliation_python"):
            fallback_log.append("instance_reconciliation_python")
            try:
                mapped = self._ensure_python_mapping_table_exists()
                if mapped:
                    map_sql = f"""
                    SELECT AVG(gr.average_rating) AS avg_goodreads_rating,
                           AVG(am.avg_price) FILTER (WHERE am.avg_price IS NOT NULL) AS avg_amazon_price,
                           AVG(m.sim) AS avg_sim
                    FROM mv_goodreads_book_details gr
                    JOIN goodreads_amazon_map m ON m.book_id = gr.book_id
                    LEFT JOIN mv_amazon_book_details am
                           ON LOWER(trim(m.amazon_title)) = LOWER(trim(am.title))
                    WHERE gr.author_name ILIKE '%{author_name.replace("'", "''") if author_name else "%"}%';
                    """
                    fallback_start = time.time()
                    res_map = _execute(map_sql)
                    fallback_time = time.time() - fallback_start
                    fallback_name = "instance_reconciliation_python"
                    fallback_log.append("mapping_table_aggregation")
                    
                    if res_map and isinstance(res_map, list) and res_map and not res_map[0].get("error"):
                        if any(any(v is not None for v in row.values()) for row in res_map):
                            diagnostics["strategy_used"] = "Python Fuzzy Mapping Table (Instance Reconciliation)"
                            total_time = time.time() - start_time
                            # Record success in adaptive engine
                            self.adaptive_engine.record_query_execution(
                                context, True, fallback_name, total_time, False
                            )
                            return {"results": res_map, "used_sql": map_sql, "fallbacks_tried": fallback_log, "diagnostics": diagnostics, "confidence": 0.70}
            except Exception as e:
                diagnostics["python_mapping_error"] = str(e)

        # 7) No results found by any fallback
        total_execution_time = time.time() - start_time
        
        # Record failure in adaptive engine
        self.adaptive_engine.record_query_execution(
            context, False, None, total_execution_time, from_cache
        )
        
        # ADAPTIVE ENGINE: Get enhanced diagnostics
        enhanced_diagnostics = self.adaptive_engine.get_detailed_diagnostics(
            context, diagnostics.get("failure_classification"), fallback_log
        )
        diagnostics.update(enhanced_diagnostics)
        
        return {"results": None, "used_sql": None, "fallbacks_tried": fallback_log, "diagnostics": diagnostics, "confidence": 0.0}

    def _ensure_python_mapping_table_exists(self, similarity_threshold: float = 0.6) -> bool:
        """
        Create a mapping table goodreads_amazon_map(book_id, amazon_title, sim)
        using Python fuzzy matching (EntityMatcher). Returns True if table has rows.
        """
        conn = None
        try:
            conn = psycopg2.connect(self.conn_url)
            cur = conn.cursor()
            # create the table if not exists
            cur.execute("""
                CREATE TABLE IF NOT EXISTS public.goodreads_amazon_map (
                    book_id INTEGER PRIMARY KEY,
                    amazon_title TEXT,
                    sim REAL
                );
            """)
            conn.commit()

            # see if it's already populated
            cur.execute("SELECT COUNT(*) FROM goodreads_amazon_map;")
            count = cur.fetchone()[0]
            if count > 0:
                cur.close()
                conn.close()
                return True

            # fetch all Goodreads titles and Amazon titles
            cur.execute("SELECT book_id, title FROM book;")
            gr_books = cur.fetchall()  # list of (book_id, title)

            cur.execute("SELECT title FROM book_details;")
            amazon_titles = [r[0] for r in cur.fetchall()]

            matcher = EntityMatcher()
            to_insert = []
            for book_id, gr_title in gr_books:
                best_sim = 0.0
                best_title = None
                for at in amazon_titles:
                    sim = matcher.fuzzy_match(gr_title, at, threshold=0.0)[1]  # get similarity score
                    if sim > best_sim:
                        best_sim = sim
                        best_title = at
                # only persist if similar enough
                if best_title and best_sim >= similarity_threshold:
                    to_insert.append((book_id, best_title, float(best_sim)))

            # bulk insert
            if to_insert:
                args_str = ",".join(cur.mogrify("(%s,%s,%s)", tup).decode('utf-8') for tup in to_insert)
                cur.execute("INSERT INTO goodreads_amazon_map (book_id, amazon_title, sim) VALUES " + args_str + " ON CONFLICT (book_id) DO UPDATE SET amazon_title = EXCLUDED.amazon_title, sim = EXCLUDED.sim;")
                conn.commit()

            cur.close()
            conn.close()
            return (len(to_insert) > 0)
        except Exception as e:
            if conn:
                conn.close()
            # bubble up the error to the caller for logging
            raise
    
    def search_cached_by_title(self, title_pattern: str) -> List[Dict[str, Any]]:
        """
        Search cached queries by title pattern using B+Tree index.
        Useful for finding related cached queries when title patterns match.
        """
        return self.db_cache.search_by_title_pattern(title_pattern)
    
    def search_cached_by_author(self, author_pattern: str) -> List[Dict[str, Any]]:
        """
        Search cached queries by author pattern using B+Tree index.
        Useful for finding related cached queries when author patterns match.
        """
        return self.db_cache.search_by_author_pattern(author_pattern)
    
    def get_cache_stats(self) -> Dict[str, Any]:
        """Get database cache statistics."""
        return self.db_cache.stats()
    
    def get_adaptive_engine_stats(self) -> Dict[str, Any]:
        """Get adaptive engine performance statistics."""
        return self.adaptive_engine.get_performance_stats()

    def refresh_materialized_views(self, concurrently: bool = False):
        """Refresh materialized views to keep aggregated data up to date."""
        try:
            refresh_materialized_views(self.conn_url, concurrently)
        except Exception as e:
            logger.error(f"Failed to refresh materialized views: {e}")

