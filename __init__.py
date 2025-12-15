"""
Federation Project - Query Federation, Prompt Rewriting, and Results Integration

A federated query system that decomposes natural language queries into
structured (SQL) and unstructured (LLM) components, executes them against
multiple data sources, and integrates the results.
"""

__version__ = "1.0.0"

from .config import API_KEY, FDW_DB_URL, MODEL_NAME, FEDERATED_SCHEMA, DECOMPOSITION_JSON_SCHEMA, DecimalEncoder
from .entity_matcher import EntityMatcher
from .db_executor import DBExecutor
from .query_decomposer import QueryDecomposer

__all__ = [
    "API_KEY",
    "FDW_DB_URL",
    "MODEL_NAME",
    "FEDERATED_SCHEMA",
    "DECOMPOSITION_JSON_SCHEMA",
    "DecimalEncoder",
    "EntityMatcher",
    "DBExecutor",
    "QueryDecomposer",
]

