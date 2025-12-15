"""
Database caching with B+Tree and Hash Index algorithms for fast lookups.
Implements database-style indexing for query results and entity lookups.
"""

from typing import Dict, Optional, Any, List, Tuple
import hashlib
import json
import time
from collections import OrderedDict
from bisect import bisect_left, bisect_right


class BPlusTreeNode:
    """B+Tree node for range queries and sorted lookups."""
    
    def __init__(self, is_leaf: bool = True, max_keys: int = 3):
        self.is_leaf = is_leaf
        self.max_keys = max_keys
        self.keys: List[Any] = []
        self.values: List[Any] = [] if is_leaf else []
        self.children: List['BPlusTreeNode'] = [] if not is_leaf else []
        self.next_leaf: Optional['BPlusTreeNode'] = None  # For leaf node linking
        
    def search(self, key: Any) -> Optional[Any]:
        """Search for a key in the B+Tree."""
        if self.is_leaf:
            # Binary search in leaf node
            idx = bisect_left(self.keys, key)
            if idx < len(self.keys) and self.keys[idx] == key:
                return self.values[idx]
            return None
        else:
            # Find child to search
            idx = bisect_right(self.keys, key)
            if idx < len(self.children):
                return self.children[idx].search(key)
            return None
    
    def range_search(self, start_key: Any, end_key: Any) -> List[Any]:
        """Range search in B+Tree (for ILIKE queries and range queries)."""
        results = []
        if self.is_leaf:
            # Find start position
            start_idx = bisect_left(self.keys, start_key)
            # Find end position
            end_idx = bisect_right(self.keys, end_key)
            
            # Collect results in this leaf
            for i in range(start_idx, end_idx):
                if i < len(self.values):
                    results.append(self.values[i])
            
            # Follow next_leaf pointer if needed
            if self.next_leaf and self.keys[-1] < end_key:
                results.extend(self.next_leaf.range_search(start_key, end_key))
        else:
            # Find appropriate child
            idx = bisect_left(self.keys, start_key)
            if idx < len(self.children):
                results.extend(self.children[idx].range_search(start_key, end_key))
        return results
    
    def insert(self, key: Any, value: Any) -> Tuple[Optional['BPlusTreeNode'], Any, Optional['BPlusTreeNode']]:
        """Insert key-value pair. Returns (left, median, right) if split needed."""
        if self.is_leaf:
            # Insert in sorted order
            idx = bisect_left(self.keys, key)
            self.keys.insert(idx, key)
            self.values.insert(idx, value)
            
            # Check if split needed
            if len(self.keys) > self.max_keys:
                mid = len(self.keys) // 2
                right_node = BPlusTreeNode(is_leaf=True, max_keys=self.max_keys)
                right_node.keys = self.keys[mid:]
                right_node.values = self.values[mid:]
                right_node.next_leaf = self.next_leaf
                
                self.keys = self.keys[:mid]
                self.values = self.values[:mid]
                self.next_leaf = right_node
                
                return (self, self.keys[-1], right_node)
            return (None, None, None)
        else:
            # Find child to insert into
            idx = bisect_right(self.keys, key)
            if idx == len(self.keys):
                idx = len(self.keys) - 1
            
            left, median, right = self.children[idx].insert(key, value)
            
            if median is not None:
                # Child was split
                self.keys.insert(idx, median)
                self.children[idx] = left
                self.children.insert(idx + 1, right)
                
                if len(self.keys) > self.max_keys:
                    mid = len(self.keys) // 2
                    right_node = BPlusTreeNode(is_leaf=False, max_keys=self.max_keys)
                    right_node.keys = self.keys[mid+1:]
                    right_node.children = self.children[mid+1:]
                    
                    median_key = self.keys[mid]
                    self.keys = self.keys[:mid]
                    self.children = self.children[:mid+1]
                    
                    return (self, median_key, right_node)
            return (None, None, None)


class BPlusTree:
    """B+Tree index for primary and secondary indexes. Supports range queries."""
    
    def __init__(self, max_keys: int = 3):
        self.root: Optional[BPlusTreeNode] = BPlusTreeNode(is_leaf=True, max_keys=max_keys)
        self.max_keys = max_keys
    
    def search(self, key: Any) -> Optional[Any]:
        """Exact key lookup."""
        if self.root:
            return self.root.search(key)
        return None
    
    def range_search(self, start_key: Any, end_key: Any) -> List[Any]:
        """Range search for pattern matching (ILIKE) and range queries."""
        if self.root:
            return self.root.range_search(start_key, end_key)
        return []
    
    def insert(self, key: Any, value: Any):
        """Insert key-value pair."""
        left, median, right = self.root.insert(key, value)
        if median is not None:
            # Root was split, create new root
            new_root = BPlusTreeNode(is_leaf=False, max_keys=self.max_keys)
            new_root.keys = [median]
            new_root.children = [left, right]
            self.root = new_root
    
    def get_all(self) -> List[Tuple[Any, Any]]:
        """Get all key-value pairs (for debugging)."""
        results = []
        node = self.root
        while node and not node.is_leaf:
            node = node.children[0] if node.children else None
        
        while node:
            for i in range(len(node.keys)):
                results.append((node.keys[i], node.values[i]))
            node = node.next_leaf
        return results


class HashIndex:
    """Hash index for exact key lookups (O(1) average case)."""
    
    def __init__(self, initial_size: int = 16):
        self.size = initial_size
        self.buckets: List[List[Tuple[Any, Any]]] = [[] for _ in range(initial_size)]
        self.count = 0
        self.load_factor_threshold = 0.75
    
    def _hash(self, key: Any) -> int:
        """Hash function for keys."""
        if isinstance(key, str):
            return hash(key.lower()) % self.size
        return hash(key) % self.size
    
    def _resize(self):
        """Resize hash table when load factor is too high."""
        old_buckets = self.buckets
        self.size *= 2
        self.buckets = [[] for _ in range(self.size)]
        self.count = 0
        
        for bucket in old_buckets:
            for key, value in bucket:
                self.insert(key, value)
    
    def search(self, key: Any) -> Optional[Any]:
        """Exact key lookup - O(1) average case."""
        bucket_idx = self._hash(key)
        bucket = self.buckets[bucket_idx]
        
        for k, v in bucket:
            if k == key or (isinstance(k, str) and isinstance(key, str) and k.lower() == key.lower()):
                return v
        return None
    
    def insert(self, key: Any, value: Any):
        """Insert key-value pair."""
        if self.count / self.size > self.load_factor_threshold:
            self._resize()
        
        bucket_idx = self._hash(key)
        bucket = self.buckets[bucket_idx]
        
        # Check if key already exists
        for i, (k, v) in enumerate(bucket):
            if k == key or (isinstance(k, str) and isinstance(key, str) and k.lower() == key.lower()):
                bucket[i] = (key, value)
                return
        
        # Insert new key-value pair
        bucket.append((key, value))
        self.count += 1
    
    def delete(self, key: Any) -> bool:
        """Delete key-value pair."""
        bucket_idx = self._hash(key)
        bucket = self.buckets[bucket_idx]
        
        for i, (k, v) in enumerate(bucket):
            if k == key or (isinstance(k, str) and isinstance(key, str) and k.lower() == key.lower()):
                bucket.pop(i)
                self.count -= 1
                return True
        return False


class DatabaseCache:
    """
    Database-style cache using B+Tree and Hash Index algorithms.
    Optimized for the federated query patterns:
    - B+Tree for primary/secondary indexes (range queries, ILIKE pattern matching)
    - Hash Index for exact key lookups
    """
    
    def __init__(self, max_size: int = 1000, ttl_seconds: int = 3600):
        """
        Initialize database cache.
        
        Args:
            max_size: Maximum number of entries
            ttl_seconds: Time to live in seconds (default 1 hour)
        """
        # Hash index for exact query lookups (O(1) average)
        self.hash_index: HashIndex = HashIndex(initial_size=max_size // 4)
        
        # B+Tree for primary key lookups (book_id, author_id) - supports range queries
        self.primary_key_index: BPlusTree = BPlusTree(max_keys=5)
        
        # B+Tree for secondary indexes (title, author_name) - supports ILIKE pattern matching
        self.title_index: BPlusTree = BPlusTree(max_keys=5)
        self.author_name_index: BPlusTree = BPlusTree(max_keys=5)
        
        # LRU cache for eviction
        self.access_order: OrderedDict[str, float] = OrderedDict()
        self.cache_data: Dict[str, Dict[str, Any]] = {}
        self.max_size = max_size
        self.ttl_seconds = ttl_seconds
    
    def _generate_key(self, query: str, cache_type: str = "query") -> str:
        """Generate cache key from query."""
        normalized = query.strip().lower()
        return hashlib.md5(f"{cache_type}:{normalized}".encode()).hexdigest()
    
    def _extract_entities(self, query: str) -> Dict[str, Any]:
        """Extract entities from query for indexing."""
        entities = {
            "book_id": None,
            "author_id": None,
            "title": None,
            "author_name": None
        }
        
        # Simple extraction (can be enhanced with regex/parsing)
        query_lower = query.lower()
        
        # Look for book_id pattern
        import re
        book_id_match = re.search(r'book_id\s*=\s*(\d+)', query_lower)
        if book_id_match:
            entities["book_id"] = int(book_id_match.group(1))
        
        author_id_match = re.search(r'author_id\s*=\s*(\d+)', query_lower)
        if author_id_match:
            entities["author_id"] = int(author_id_match.group(1))
        
        # Extract title from ILIKE patterns
        title_match = re.search(r"title\s+ilike\s+['\"]%([^%]+)%['\"]", query_lower)
        if title_match:
            entities["title"] = title_match.group(1)
        
        author_match = re.search(r"author_name\s+ilike\s+['\"]%([^%]+)%['\"]", query_lower)
        if author_match:
            entities["author_name"] = author_match.group(1)
        
        return entities
    
    def get(self, query: str, cache_type: str = "query") -> Optional[Any]:
        """Get cached result using hash index for fast lookup."""
        cache_key = self._generate_key(query, cache_type)
        
        # Fast hash index lookup
        cached_entry = self.hash_index.search(cache_key)
        if cached_entry is None:
            return None
        
        # Check TTL
        entry = self.cache_data.get(cache_key)
        if not entry:
            return None
        
        age = time.time() - entry["timestamp"]
        if age > self.ttl_seconds:
            # Expired, remove from all indexes
            self.hash_index.delete(cache_key)
            if cache_key in self.cache_data:
                del self.cache_data[cache_key]
            if cache_key in self.access_order:
                del self.access_order[cache_key]
            return None
        
        # Update access order (LRU)
        if cache_key in self.access_order:
            del self.access_order[cache_key]
        self.access_order[cache_key] = time.time()
        
        return entry["value"]
    
    def set(self, query: str, value: Any, cache_type: str = "query"):
        """Store result in cache with indexing."""
        cache_key = self._generate_key(query, cache_type)
        
        # Evict if cache is full (LRU)
        if len(self.cache_data) >= self.max_size and cache_key not in self.cache_data:
            # Remove least recently used
            lru_key = next(iter(self.access_order))
            self._evict(lru_key)
        
        # Store in hash index
        self.hash_index.insert(cache_key, value)
        
        # Store cache data
        self.cache_data[cache_key] = {
            "value": value,
            "timestamp": time.time(),
            "query": query
        }
        
        # Update access order
        if cache_key in self.access_order:
            del self.access_order[cache_key]
        self.access_order[cache_key] = time.time()
        
        # Index by entities for fast lookups
        entities = self._extract_entities(query)
        
        if entities["book_id"] is not None:
            self.primary_key_index.insert(entities["book_id"], cache_key)
        
        if entities["author_id"] is not None:
            self.primary_key_index.insert(entities["author_id"], cache_key)
        
        if entities["title"]:
            self.title_index.insert(entities["title"].lower(), cache_key)
        
        if entities["author_name"]:
            self.author_name_index.insert(entities["author_name"].lower(), cache_key)
    
    def _evict(self, cache_key: str):
        """Evict entry from all indexes."""
        if cache_key in self.cache_data:
            del self.cache_data[cache_key]
        if cache_key in self.access_order:
            del self.access_order[cache_key]
        self.hash_index.delete(cache_key)
    
    def search_by_primary_key(self, key: Any) -> List[Any]:
        """Search by primary key using B+Tree (supports range queries)."""
        cache_keys = self.primary_key_index.search(key)
        if cache_keys:
            return [self.cache_data[k]["value"] for k in ([cache_keys] if not isinstance(cache_keys, list) else cache_keys) if k in self.cache_data]
        return []
    
    def search_by_title_pattern(self, pattern: str) -> List[Any]:
        """Search by title pattern using B+Tree range search (for ILIKE queries)."""
        pattern_lower = pattern.lower()
        # Use range search for pattern matching
        cache_keys = self.title_index.range_search(pattern_lower, pattern_lower + "\uffff")
        results = []
        for key in cache_keys:
            if key in self.cache_data:
                results.append(self.cache_data[key]["value"])
        return results
    
    def search_by_author_pattern(self, pattern: str) -> List[Any]:
        """Search by author name pattern using B+Tree range search (for ILIKE queries)."""
        pattern_lower = pattern.lower()
        cache_keys = self.author_name_index.range_search(pattern_lower, pattern_lower + "\uffff")
        results = []
        for key in cache_keys:
            if key in self.cache_data:
                results.append(self.cache_data[key]["value"])
        return results
    
    def clear(self):
        """Clear all cache entries."""
        self.hash_index = HashIndex()
        self.primary_key_index = BPlusTree()
        self.title_index = BPlusTree()
        self.author_name_index = BPlusTree()
        self.cache_data.clear()
        self.access_order.clear()
    
    def stats(self) -> Dict[str, Any]:
        """Get cache statistics."""
        return {
            "size": len(self.cache_data),
            "max_size": self.max_size,
            "ttl_seconds": self.ttl_seconds,
            "hash_index_size": self.hash_index.count,
            "primary_key_index_size": len(self.primary_key_index.get_all()),
            "title_index_size": len(self.title_index.get_all()),
            "author_index_size": len(self.author_name_index.get_all())
        }


class QueryCache:
    """Simple LRU cache wrapper for backward compatibility."""
    
    def __init__(self, max_size: int = 100, ttl_seconds: int = 3600):
        """
        Initialize cache.
        
        Args:
            max_size: Maximum number of entries
            ttl_seconds: Time to live in seconds (default 1 hour)
        """
        self.cache: Dict[str, Dict[str, Any]] = {}
        self.max_size = max_size
        self.ttl_seconds = ttl_seconds
    
    def _generate_key(self, query: str, cache_type: str = "decomposition") -> str:
        """Generate cache key from query."""
        normalized = query.strip().lower()
        return hashlib.md5(f"{cache_type}:{normalized}".encode()).hexdigest()
    
    def get(self, query: str, cache_type: str = "decomposition") -> Optional[Any]:
        """Get cached result if available and not expired."""
        key = self._generate_key(query, cache_type)
        
        if key not in self.cache:
            return None
        
        entry = self.cache[key]
        age = time.time() - entry["timestamp"]
        
        if age > self.ttl_seconds:
            # Expired, remove it
            del self.cache[key]
            return None
        
        return entry["value"]
    
    def set(self, query: str, value: Any, cache_type: str = "decomposition"):
        """Store result in cache."""
        key = self._generate_key(query, cache_type)
        
        # Remove oldest entries if cache is full
        if len(self.cache) >= self.max_size and key not in self.cache:
            # Remove oldest entry
            oldest_key = min(self.cache.keys(), key=lambda k: self.cache[k]["timestamp"])
            del self.cache[oldest_key]
        
        self.cache[key] = {
            "value": value,
            "timestamp": time.time()
        }
    
    def clear(self):
        """Clear all cache entries."""
        self.cache.clear()
    
    def stats(self) -> Dict[str, Any]:
        """Get cache statistics."""
        return {
            "size": len(self.cache),
            "max_size": self.max_size,
            "ttl_seconds": self.ttl_seconds
        }


# Global cache instances
_decomposition_cache = QueryCache(max_size=200, ttl_seconds=3600)
_llm_cache = QueryCache(max_size=100, ttl_seconds=1800)  # Shorter TTL for LLM responses
_database_cache = DatabaseCache(max_size=1000, ttl_seconds=3600)  # Database cache with B+Tree and Hash Index


def get_decomposition_cache() -> QueryCache:
    """Get the global decomposition cache."""
    return _decomposition_cache


def get_llm_cache() -> QueryCache:
    """Get the global LLM response cache."""
    return _llm_cache


def get_database_cache() -> DatabaseCache:
    """Get the global database cache with B+Tree and Hash Index algorithms."""
    return _database_cache

