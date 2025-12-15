"""
Entity Matching Utilities

This module implements entity matching algorithms for joining data from different sources.
Uses string matching, fuzzy matching, and normalization techniques.
"""

import re
from typing import List, Dict, Any, Tuple

# --- Entity Matching Utilities ---
try:
    from difflib import SequenceMatcher
except ImportError:
    SequenceMatcher = None


class EntityMatcher:
    """
    Implements entity matching algorithms for joining data from different sources.
    Uses string matching, fuzzy matching, and normalization techniques.
    """
    
    @staticmethod
    def normalize_string(s: str) -> str:
        """Normalize string for comparison: lowercase, remove extra spaces, punctuation."""
        if not s:
            return ""
        # Convert to lowercase
        s = s.lower()
        # Remove extra whitespace
        s = re.sub(r'\s+', ' ', s.strip())
        # Remove common punctuation
        s = re.sub(r'[^\w\s]', '', s)
        return s
    
    @staticmethod
    def jaccard_similarity(str1: str, str2: str) -> float:
        """Calculate Jaccard similarity between two strings."""
        set1 = set(str1.split())
        set2 = set(str2.split())
        if not set1 and not set2:
            return 1.0
        intersection = len(set1 & set2)
        union = len(set1 | set2)
        return intersection / union if union > 0 else 0.0
    
    @staticmethod
    def sequence_similarity(str1: str, str2: str) -> float:
        """Calculate sequence similarity using difflib."""
        if SequenceMatcher:
            return SequenceMatcher(None, str1, str2).ratio()
        # Fallback: simple character overlap
        return len(set(str1) & set(str2)) / len(set(str1) | set(str2)) if (str1 or str2) else 0.0
    
    @staticmethod
    def fuzzy_match(str1: str, str2: str, threshold: float = 0.7) -> Tuple[bool, float]:
        """
        Perform fuzzy matching between two strings.
        Returns (is_match, similarity_score)
        """
        if not str1 or not str2:
            return False, 0.0
        
        # Normalize both strings
        norm1 = EntityMatcher.normalize_string(str1)
        norm2 = EntityMatcher.normalize_string(str2)
        
        # Exact match after normalization
        if norm1 == norm2:
            return True, 1.0
        
        # Calculate multiple similarity metrics
        jaccard_sim = EntityMatcher.jaccard_similarity(norm1, norm2)
        seq_sim = EntityMatcher.sequence_similarity(norm1, norm2)
        
        # Weighted average
        combined_sim = (jaccard_sim * 0.4 + seq_sim * 0.6)
        
        return combined_sim >= threshold, combined_sim
    
    @staticmethod
    def match_entities_in_results(sql_results: List[Dict], llm_answer: str) -> Dict[str, Any]:
        """
        Extract and match entities from SQL results with entities mentioned in LLM answer.
        Returns a dictionary with matched entities and their context.
        """
        if not sql_results or not llm_answer:
            return {"matched_entities": [], "extraction_confidence": 0.0}
        
        matched_entities = []
        
        # Extract potential entities from SQL results (titles, authors, etc.)
        sql_entities = []
        for row in sql_results:
            if isinstance(row, dict):
                for key, value in row.items():
                    if isinstance(value, str) and len(value) > 3:
                        # Look for title, author, publisher fields
                        if any(term in key.lower() for term in ['title', 'author', 'publisher', 'name']):
                            sql_entities.append((key, value))
        
        # Try to find mentions of these entities in LLM answer
        llm_lower = llm_answer.lower()
        for field, entity_value in sql_entities:
            norm_entity = EntityMatcher.normalize_string(entity_value)
            # Check if entity appears in LLM answer
            if norm_entity in llm_lower or any(
                EntityMatcher.fuzzy_match(norm_entity, word, threshold=0.6)[0]
                for word in llm_lower.split()
                if len(word) > 3
            ):
                matched_entities.append({
                    "field": field,
                    "value": entity_value,
                    "mentioned_in_llm": True
                })
        
        return {
            "matched_entities": matched_entities,
            "extraction_confidence": len(matched_entities) / len(sql_entities) if sql_entities else 0.0
        }

