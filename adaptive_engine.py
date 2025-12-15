"""
Adaptive Engine Module

This module implements an intelligent adaptive engine that learns from query patterns,
tracks performance metrics, and optimizes fallback strategies for federated queries.

Features:
- Query pattern recognition
- Performance metrics tracking
- Adaptive fallback selection
- Learning from past queries
- Integration with caching system
"""

from typing import Dict, List, Any, Optional, Tuple
from collections import defaultdict, deque
import time
import json
import logging
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)


class QueryPattern:
    """Represents a query pattern for learning and optimization."""
    
    def __init__(self, pattern_type: str, entity_type: str, data_interest: List[str]):
        self.pattern_type = pattern_type  # e.g., "author_rating", "book_price"
        self.entity_type = entity_type  # AUTHOR, BOOK, etc.
        self.data_interest = data_interest
        self.success_count = 0
        self.failure_count = 0
        self.fallback_success = defaultdict(int)  # fallback_name -> success_count
        self.avg_execution_time = 0.0
        self.last_used = None
        
    def record_success(self, fallback_used: str, execution_time: float):
        """Record a successful query execution."""
        self.success_count += 1
        if fallback_used:
            self.fallback_success[fallback_used] += 1
        # Update average execution time (exponential moving average)
        alpha = 0.1
        self.avg_execution_time = alpha * execution_time + (1 - alpha) * self.avg_execution_time
        self.last_used = datetime.now()
    
    def record_failure(self):
        """Record a failed query execution."""
        self.failure_count += 1
        self.last_used = datetime.now()
    
    def get_success_rate(self) -> float:
        """Get success rate for this pattern."""
        total = self.success_count + self.failure_count
        return self.success_count / total if total > 0 else 0.0
    
    def get_best_fallback(self) -> Optional[str]:
        """Get the most successful fallback for this pattern."""
        if not self.fallback_success:
            return None
        return max(self.fallback_success.items(), key=lambda x: x[1])[0]
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "pattern_type": self.pattern_type,
            "entity_type": self.entity_type,
            "data_interest": self.data_interest,
            "success_count": self.success_count,
            "failure_count": self.failure_count,
            "fallback_success": dict(self.fallback_success),
            "avg_execution_time": self.avg_execution_time,
            "success_rate": self.get_success_rate(),
            "best_fallback": self.get_best_fallback()
        }


class AdaptiveEngine:
    """
    Adaptive Engine that learns from query patterns and optimizes fallback strategies.
    
    Features:
    1. Pattern Recognition: Identifies query patterns (author queries, book queries, etc.)
    2. Performance Tracking: Tracks execution times and success rates
    3. Learning: Learns which fallbacks work best for which patterns
    4. Optimization: Skips unnecessary fallbacks based on learned patterns
    5. Diagnostics: Provides detailed failure analysis
    """
    
    def __init__(self, max_patterns: int = 1000, learning_enabled: bool = True):
        """
        Initialize the adaptive engine.
        
        Args:
            max_patterns: Maximum number of patterns to track
            learning_enabled: Whether to enable learning from past queries
        """
        self.patterns: Dict[str, QueryPattern] = {}
        self.max_patterns = max_patterns
        self.learning_enabled = learning_enabled
        
        # Performance metrics
        self.total_queries = 0
        self.successful_queries = 0
        self.failed_queries = 0
        self.cache_hits = 0
        self.cache_misses = 0
        
        # Recent query history (for pattern detection)
        self.recent_queries: deque = deque(maxlen=100)
        
        # Fallback performance tracking
        self.fallback_stats = defaultdict(lambda: {
            "success_count": 0,
            "failure_count": 0,
            "avg_time": 0.0,
            "total_time": 0.0
        })
    
    def _generate_pattern_key(self, entity_type: str, data_interest: List[str]) -> str:
        """Generate a unique key for a query pattern."""
        interest_str = "_".join(sorted(data_interest)) if data_interest else "none"
        return f"{entity_type}_{interest_str}"
    
    def _identify_pattern(self, context: Dict[str, Any]) -> Optional[QueryPattern]:
        """Identify or create a query pattern from context."""
        if not context:
            return None
        
        entity_type = context.get("entity_type", "NONE")
        data_interest = context.get("data_interest", [])
        
        pattern_key = self._generate_pattern_key(entity_type, data_interest)
        
        if pattern_key not in self.patterns:
            if len(self.patterns) >= self.max_patterns:
                # Remove least recently used pattern
                lru_key = min(
                    self.patterns.keys(),
                    key=lambda k: self.patterns[k].last_used or datetime.min
                )
                del self.patterns[lru_key]
            
            pattern_type = f"{entity_type}_{'_'.join(data_interest[:2])}" if data_interest else entity_type
            
            self.patterns[pattern_key] = QueryPattern(pattern_type, entity_type, data_interest)
        
        return self.patterns[pattern_key]
    
    def get_optimized_fallback_order(
        self, 
        context: Dict[str, Any], 
        failure_classification: Optional[str] = None
    ) -> List[str]:
        """
        Get optimized fallback order based on learned patterns.
        
        Returns a list of fallback strategy names in order of preference.
        """
        if not self.learning_enabled:
            # Default fallback order
            return [
                "targeted_sparsity_resolution",
                "syntactic_title_harmonization",
                "granularity_mismatch_resolution",
                "instance_reconciliation_pg_trgm",
                "instance_reconciliation_python"
            ]
        
        pattern = self._identify_pattern(context)
        if not pattern:
            return self._get_default_fallback_order(failure_classification)
        
        # Get best fallback for this pattern
        best_fallback = pattern.get_best_fallback()
        
        # Build optimized order
        fallback_order = []
        
        # If we have a best fallback, try it first
        if best_fallback:
            fallback_order.append(best_fallback)
        
        # Add other fallbacks in order of success rate
        default_order = self._get_default_fallback_order(failure_classification)
        for fallback in default_order:
            if fallback != best_fallback:
                fallback_order.append(fallback)
        
        return fallback_order
    
    def _get_default_fallback_order(self, failure_classification: Optional[str]) -> List[str]:
        """Get default fallback order based on failure classification."""
        if failure_classification == "DATA_SPARSITY_AMAZON":
            return [
                "targeted_sparsity_resolution",
                "granularity_mismatch_resolution",
                "instance_reconciliation_python"
            ]
        elif failure_classification == "DATA_SPARSITY_GOODREADS":
            return [
                "targeted_sparsity_resolution",
                "instance_reconciliation_python"
            ]
        elif failure_classification == "ENTITY_EXISTS_TITLE_MISMATCH":
            return [
                "syntactic_title_harmonization",
                "granularity_mismatch_resolution",
                "instance_reconciliation_pg_trgm",
                "instance_reconciliation_python"
            ]
        else:
            return [
                "targeted_sparsity_resolution",
                "syntactic_title_harmonization",
                "granularity_mismatch_resolution",
                "instance_reconciliation_pg_trgm",
                "instance_reconciliation_python"
            ]
    
    def record_query_execution(
        self,
        context: Dict[str, Any],
        success: bool,
        fallback_used: Optional[str],
        execution_time: float,
        from_cache: bool = False
    ):
        """Record a query execution for learning."""
        self.total_queries += 1
        
        if from_cache:
            self.cache_hits += 1
        else:
            self.cache_misses += 1
        
        if success:
            self.successful_queries += 1
        else:
            self.failed_queries += 1
        
        # Record in pattern
        pattern = self._identify_pattern(context)
        if pattern:
            if success:
                pattern.record_success(fallback_used or "original", execution_time)
            else:
                pattern.record_failure()
        
        # Record fallback stats
        if fallback_used:
            stats = self.fallback_stats[fallback_used]
            if success:
                stats["success_count"] += 1
            else:
                stats["failure_count"] += 1
            
            # Update average time
            total_count = stats["success_count"] + stats["failure_count"]
            stats["total_time"] += execution_time
            stats["avg_time"] = stats["total_time"] / total_count if total_count > 0 else 0.0
        
        # Add to recent queries
        self.recent_queries.append({
            "context": context,
            "success": success,
            "fallback_used": fallback_used,
            "execution_time": execution_time,
            "timestamp": datetime.now()
        })
    
    def get_performance_stats(self) -> Dict[str, Any]:
        """Get comprehensive performance statistics."""
        success_rate = (self.successful_queries / self.total_queries * 100) if self.total_queries > 0 else 0.0
        cache_hit_rate = (self.cache_hits / (self.cache_hits + self.cache_misses) * 100) if (self.cache_hits + self.cache_misses) > 0 else 0.0
        
        # Top patterns by success rate
        top_patterns = sorted(
            self.patterns.values(),
            key=lambda p: p.get_success_rate(),
            reverse=True
        )[:10]
        
        return {
            "total_queries": self.total_queries,
            "successful_queries": self.successful_queries,
            "failed_queries": self.failed_queries,
            "success_rate": f"{success_rate:.2f}%",
            "cache_hits": self.cache_hits,
            "cache_misses": self.cache_misses,
            "cache_hit_rate": f"{cache_hit_rate:.2f}%",
            "patterns_tracked": len(self.patterns),
            "top_patterns": [p.to_dict() for p in top_patterns],
            "fallback_stats": {
                name: {
                    "success_count": stats["success_count"],
                    "failure_count": stats["failure_count"],
                    "success_rate": f"{(stats['success_count'] / (stats['success_count'] + stats['failure_count']) * 100) if (stats['success_count'] + stats['failure_count']) > 0 else 0:.2f}%",
                    "avg_time_ms": f"{stats['avg_time'] * 1000:.2f}"
                }
                for name, stats in self.fallback_stats.items()
            }
        }
    
    def get_detailed_diagnostics(
        self,
        context: Dict[str, Any],
        failure_classification: Optional[str],
        fallbacks_tried: List[str]
    ) -> Dict[str, Any]:
        """Get detailed diagnostics for a query failure."""
        pattern = self._identify_pattern(context)
        
        diagnostics = {
            "failure_classification": failure_classification,
            "fallbacks_tried": fallbacks_tried,
            "pattern_info": pattern.to_dict() if pattern else None,
            "recommendations": []
        }
        
        # Generate recommendations
        if pattern:
            success_rate = pattern.get_success_rate()
            if success_rate < 0.5:
                diagnostics["recommendations"].append(
                    f"Pattern '{pattern.pattern_type}' has low success rate ({success_rate:.1%}). "
                    "Consider reviewing entity matching or data quality."
                )
            
            best_fallback = pattern.get_best_fallback()
            if best_fallback and best_fallback not in fallbacks_tried:
                diagnostics["recommendations"].append(
                    f"Pattern typically succeeds with '{best_fallback}' fallback, but it wasn't tried."
                )
        
        # Check fallback stats
        for fallback in fallbacks_tried:
            if fallback in self.fallback_stats:
                stats = self.fallback_stats[fallback]
                total = stats["success_count"] + stats["failure_count"]
                if total > 0:
                    success_rate = stats["success_count"] / total
                    if success_rate < 0.3:
                        diagnostics["recommendations"].append(
                            f"Fallback '{fallback}' has low success rate ({success_rate:.1%}). "
                            "Consider alternative strategies."
                        )
        
        return diagnostics
    
    def export_learning_data(self) -> Dict[str, Any]:
        """Export learning data for persistence."""
        return {
            "patterns": {key: pattern.to_dict() for key, pattern in self.patterns.items()},
            "fallback_stats": dict(self.fallback_stats),
            "performance_stats": {
                "total_queries": self.total_queries,
                "successful_queries": self.successful_queries,
                "failed_queries": self.failed_queries,
                "cache_hits": self.cache_hits,
                "cache_misses": self.cache_misses
            },
            "exported_at": datetime.now().isoformat()
        }
    
    def import_learning_data(self, data: Dict[str, Any]):
        """Import learning data from persistence."""
        try:
            # Import patterns
            if "patterns" in data:
                for key, pattern_data in data["patterns"].items():
                    pattern = QueryPattern(
                        pattern_data["pattern_type"],
                        pattern_data["entity_type"],
                        pattern_data["data_interest"]
                    )
                    pattern.success_count = pattern_data.get("success_count", 0)
                    pattern.failure_count = pattern_data.get("failure_count", 0)
                    pattern.fallback_success = defaultdict(int, pattern_data.get("fallback_success", {}))
                    pattern.avg_execution_time = pattern_data.get("avg_execution_time", 0.0)
                    self.patterns[key] = pattern
            
            # Import fallback stats
            if "fallback_stats" in data:
                self.fallback_stats = defaultdict(lambda: {
                    "success_count": 0,
                    "failure_count": 0,
                    "avg_time": 0.0,
                    "total_time": 0.0
                }, data["fallback_stats"])
            
            # Import performance stats
            if "performance_stats" in data:
                stats = data["performance_stats"]
                self.total_queries = stats.get("total_queries", 0)
                self.successful_queries = stats.get("successful_queries", 0)
                self.failed_queries = stats.get("failed_queries", 0)
                self.cache_hits = stats.get("cache_hits", 0)
                self.cache_misses = stats.get("cache_misses", 0)
            
            logger.info("Successfully imported learning data")
        except Exception as e:
            logger.error(f"Error importing learning data: {e}")


# Global adaptive engine instance
_adaptive_engine = AdaptiveEngine(learning_enabled=True)


def get_adaptive_engine() -> AdaptiveEngine:
    """Get the global adaptive engine instance."""
    return _adaptive_engine

