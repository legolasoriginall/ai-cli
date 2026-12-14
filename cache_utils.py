"""Shared LRU cache implementation for ai-cli.

Provides thread-safe LRU caches with configurable size limits.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Any, Generic, TypeVar

KT = TypeVar("KT")
VT = TypeVar("VT")


class LRUCache(Generic[KT, VT]):
    """Thread-safe LRU cache with configurable max size."""

    def __init__(self, max_size: int = 128) -> None:
        if max_size <= 0:
            raise ValueError("max_size must be positive")
        self._cache: OrderedDict[KT, VT] = OrderedDict()
        self._max_size = max_size
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: KT) -> VT | None:
        """Get value if present, updating LRU order."""
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                self.hits += 1
                return self._cache[key]
            self.misses += 1
            return None

    def set(self, key: KT, value: VT) -> None:
        """Set value, evicting LRU if necessary."""
        with self._lock:
            self._cache[key] = value
            self._cache.move_to_end(key)
            while len(self._cache) > self._max_size:
                self._cache.popitem(last=False)

    def pop(self, key: KT, default: Any = None) -> VT | Any:
        """Remove and return value for key."""
        with self._lock:
            return self._cache.pop(key, default)

    def clear(self) -> None:
        """Clear all entries and reset stats."""
        with self._lock:
            self._cache.clear()
            self.hits = 0
            self.misses = 0

    def __len__(self) -> int:
        with self._lock:
            return len(self._cache)

    def __contains__(self, key: KT) -> bool:
        with self._lock:
            return key in self._cache

    def stats(self) -> dict[str, int]:
        """Return cache statistics."""
        with self._lock:
            return {
                "size": len(self._cache),
                "max": self._max_size,
                "hits": self.hits,
                "misses": self.misses,
            }

    def items(self) -> list[tuple[KT, VT]]:
        """Return all items as list (newest first)."""
        with self._lock:
            return list(self._cache.items())


class TokenCache(LRUCache[str, Any]):
    """Specialized cache for tokenized prompts."""

    def __init__(self, max_size: int = 64) -> None:
        super().__init__(max_size)

    def get_or_encode(self, key: str, tokenizer: Any, text: str) -> Any:
        """Get cached encoding or encode and cache."""
        cached = self.get(key)
        if cached is not None:
            return cached
        encoded = tokenizer(text, return_tensors="pt")
        self.set(key, encoded)
        return encoded
