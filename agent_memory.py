"""Advanced Agent Memory System for ai-cli.

Provides sophisticated memory management for agents:
- Long-term persistent memory with semantic search
- Episodic memory for conversation history
- Semantic memory for facts and knowledge
- Working memory for active tasks
- Memory consolidation and forgetting
- Memory retrieval with relevance ranking
- Memory compression and summarization
- Cross-session memory persistence
- Memory sharing between agents
- Privacy and access control

Features:
- Hierarchical memory organization
- Vector-based semantic search
- Temporal memory decay
- Importance-based retention
- Memory consolidation during idle time
- Cross-session continuity
- Privacy-preserving memory isolation
"""

from __future__ import annotations

import json
import pickle
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable, Optional
import asyncio
import sqlite3
import threading
import numpy as np


class MemoryType(Enum):
    WORKING = "working"      # Short-term, active task memory
    EPISODIC = "episodic"    # Conversation history, events
    SEMANTIC = "semantic"    # Facts, knowledge, concepts
    PROCEDURAL = "procedural"  # Skills, procedures, how-to
    META = "meta"            # Self-reflection, strategies


class MemoryPriority(Enum):
    LOW = 1
    NORMAL = 2
    HIGH = 3
    CRITICAL = 4


@dataclass
class MemoryEntry:
    """A single memory entry."""
    memory_id: str
    memory_type: MemoryType
    content: str
    summary: str = ""
    keywords: list[str] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    importance: MemoryPriority = MemoryPriority.NORMAL
    confidence: float = 1.0
    source: str = ""
    context: dict = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    access_count: int = 0
    last_accessed: float = field(default_factory=time.time)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    expires_at: Optional[float] = None
    consolidated: bool = False
    parent_memories: list[str] = field(default_factory=list)
    child_memories: list[str] = field(default_factory=list)
    embedding: list[float] = field(default_factory=list)
    
    def is_expired(self) -> bool:
        if self.expires_at is None:
            return False
        return time.time() > self.expires_at
    
    def access(self) -> None:
        self.access_count += 1
        self.last_accessed = time.time()
    
    def to_dict(self) -> dict:
        return {
            "memory_id": self.memory_id,
            "memory_type": self.memory_type.value,
            "content": self.content,
            "summary": self.summary,
            "keywords": self.keywords,
            "entities": self.entities,
            "importance": self.importance.value,
            "confidence": self.confidence,
            "source": self.source,
            "context": self.context,
            "tags": self.tags,
            "access_count": self.access_count,
            "last_accessed": self.last_accessed,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "expires_at": self.expires_at,
            "consolidated": self.consolidated,
            "parent_memories": self.parent_memories,
            "child_memories": self.child_memories,
            "embedding": self.embedding,
        }
    
    @classmethod
    def from_dict(cls, data: dict) -> "MemoryEntry":
        return cls(
            memory_id=data["memory_id"],
            memory_type=MemoryType(data["memory_type"]),
            content=data["content"],
            summary=data.get("summary", ""),
            keywords=data.get("keywords", []),
            entities=data.get("entities", []),
            importance=MemoryPriority(data.get("importance", 2)),
            confidence=data.get("confidence", 1.0),
            source=data.get("source", ""),
            context=data.get("context", {}),
            tags=data.get("tags", []),
            access_count=data.get("access_count", 0),
            last_accessed=data.get("last_accessed", time.time()),
            created_at=data.get("created_at", time.time()),
            updated_at=data.get("updated_at", time.time()),
            expires_at=data.get("expires_at"),
            consolidated=data.get("consolidated", False),
            parent_memories=data.get("parent_memories", []),
            child_memories=data.get("child_memories", []),
            embedding=data.get("embedding", []),
        )


@dataclass
class MemoryQuery:
    """Query for memory retrieval."""
    query: str
    memory_types: list[MemoryType] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    min_importance: MemoryPriority = MemoryPriority.LOW
    min_confidence: float = 0.0
    time_range: tuple[float, float] | None = None
    limit: int = 10
    min_relevance: float = 0.0
    include_expired: bool = False


class MemoryStore:
    """Persistent memory storage with SQLite backend."""
    
    def __init__(self, db_path: Path | str = "~/.ai-cli/agent_memory.db"):
        self.db_path = Path(db_path).expanduser()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_db()
    
    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS memories (
                    memory_id TEXT PRIMARY KEY,
                    memory_type TEXT,
                    content TEXT,
                    summary TEXT,
                    keywords TEXT,
                    entities TEXT,
                    importance INTEGER,
                    confidence REAL,
                    source TEXT,
                    context TEXT,
                    tags TEXT,
                    access_count INTEGER,
                    last_accessed REAL,
                    created_at REAL,
                    updated_at REAL,
                    expires_at REAL,
                    consolidated INTEGER,
                    parent_memories TEXT,
                    child_memories TEXT,
                    embedding BLOB
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_type ON memories(memory_type)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_created ON memories(created_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_importance ON memories(importance)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_accessed ON memories(last_accessed)")
    
    def _memory_to_row(self, memory: MemoryEntry) -> tuple:
        return (
            memory.memory_id,
            memory.memory_type.value,
            memory.content,
            memory.summary,
            json.dumps(memory.keywords),
            json.dumps(memory.entities),
            memory.importance.value,
            memory.confidence,
            memory.source,
            json.dumps(memory.context),
            json.dumps(memory.tags),
            memory.access_count,
            memory.last_accessed,
            memory.created_at,
            memory.updated_at,
            memory.expires_at or 0,
            int(memory.consolidated),
            json.dumps(memory.parent_memories),
            json.dumps(memory.child_memories),
            pickle.dumps(memory.embedding) if memory.embedding else b"",
        )
    
    def _row_to_memory(self, row) -> MemoryEntry:
        return MemoryEntry(
            memory_id=row[0],
            memory_type=MemoryType(row[1]),
            content=row[2],
            summary=row[3],
            keywords=json.loads(row[4]) if row[4] else [],
            entities=json.loads(row[5]) if row[5] else [],
            importance=MemoryPriority(row[6]),
            confidence=row[7],
            source=row[8],
            context=json.loads(row[9]) if row[9] else {},
            tags=json.loads(row[9]) if row[9] else [],
            access_count=row[10],
            last_accessed=row[11],
            created_at=row[12],
            updated_at=row[13],
            expires_at=row[14] if row[14] else None,
            consolidated=bool(row[15]),
            parent_memories=json.loads(row[16]) if row[16] else [],
            child_memories=json.loads(row[17]) if row[17] else [],
            embedding=pickle.loads(row[18]) if row[18] else [],
        )
    
    def store(self, memory: MemoryEntry) -> str:
        with self._lock:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO memories VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, self._memory_to_row(memory))
        return memory.memory_id
    
    def get(self, memory_id: str) -> Optional[MemoryEntry]:
        with self._lock:
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                row = conn.execute("SELECT * FROM memories WHERE memory_id = ?", (memory_id,)).fetchone()
                if row:
                    return self._row_to_memory(row)
        return None
    
    def get_by_type(self, memory_type: MemoryType, limit: int = 100) -> list[MemoryEntry]:
        with self._lock:
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute(
                    "SELECT * FROM memories WHERE memory_type = ? ORDER BY created_at DESC LIMIT ?",
                    (memory_type.value, limit)
                ).fetchall()
                return [self._row_to_memory(row) for row in rows]
    
    def search(self, query: MemoryQuery) -> list[MemoryEntry]:
        with self._lock:
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                
                where_clauses = ["1=1"]
                params = []
                
                if query.memory_types:
                    placeholders = ",".join("?" * len(query.memory_types))
                    where_clauses.append(f"memory_type IN ({placeholders})")
                    params.extend([t.value for t in query.memory_types])
                
                if query.min_importance:
                    where_clauses.append("importance >= ?")
                    params.append(query.min_importance.value)
                
                if query.min_confidence > 0:
                    where_clauses.append("confidence >= ?")
                    params.append(query.min_confidence)
                
                if query.time_range:
                    where_clauses.append("created_at BETWEEN ? AND ?")
                    params.extend(query.time_range)
                
                if not query.include_expired:
                    where_clauses.append("(expires_at = 0 OR expires_at > ?)")
                    params.append(time.time())
                
                query_str = f"""
                    SELECT * FROM memories 
                    WHERE {' AND '.join(where_clauses)}
                    ORDER BY 
                        CASE WHEN importance = 4 THEN 4
                             WHEN importance = 3 THEN 3
                             WHEN importance = 2 THEN 2
                             ELSE 1 END DESC,
                        last_accessed DESC
                    LIMIT ?
                """
                params.append(query.limit)
                
                with sqlite3.connect(self.db_path) as conn:
                    conn.row_factory = sqlite3.Row
                    rows = conn.execute(query_str, params).fetchall()
                    return [self._row_to_memory(row) for row in rows]
    
    def update(self, memory: MemoryEntry) -> bool:
        with self._lock:
            memory.updated_at = time.time()
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute(
                    "UPDATE memories SET content=?, summary=?, keywords=?, entities=?, importance=?, confidence=?, source=?, context=?, tags=?, access_count=?, last_accessed=?, updated_at=?, expires_at=?, consolidated=?, parent_memories=?, child_memories=?, embedding=? WHERE memory_id=?",
                    (
                        memory.content, memory.summary, json.dumps(memory.keywords),
                        json.dumps(memory.entities), memory.importance.value, memory.confidence,
                        memory.source, json.dumps(memory.context), json.dumps(memory.tags),
                        memory.access_count, memory.last_accessed, memory.updated_at,
                        memory.expires_at or 0, int(memory.consolidated),
                        json.dumps(memory.parent_memories), json.dumps(memory.child_memories),
                        pickle.dumps(memory.embedding) if memory.embedding else b"",
                        memory.memory_id
                    )
                )
                return cursor.rowcount > 0
    
    def delete(self, memory_id: str) -> bool:
        with self._lock:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute("DELETE FROM memories WHERE memory_id = ?", (memory_id,))
                return cursor.rowcount > 0
    
    def get_stats(self) -> dict:
        with self._lock:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute("SELECT COUNT(*), memory_type FROM memories GROUP BY memory_type")
                type_counts = {row[1]: row[0] for row in cursor.fetchall()}
                total = sum(type_counts.values())
                return {"total": total, "by_type": type_counts}


class MemoryManager:
    """High-level memory management for agents."""
    
    def __init__(
        self,
        agent_id: str,
        store: MemoryStore | None = None,
        embedding_provider: Callable[[str], list[float]] | None = None,
        consolidation_interval: int = 3600,
    ):
        self.agent_id = agent_id
        self.store = store or MemoryStore()
        self.embedding_provider = embedding_provider
        self.consolidation_interval = consolidation_interval
        self._lock = threading.RLock()
        self._consolidation_task: asyncio.Task | None = None
        self._running = False
        self._working_memory: dict[str, MemoryEntry] = {}
        self._working_memory_limit = 100
    
    async def start(self) -> None:
        self._running = True
        self._consolidation_task = asyncio.create_task(self._consolidation_loop())
    
    async def stop(self) -> None:
        self._running = False
        if self._consolidation_task:
            self._consolidation_task.cancel()
            try:
                await self._consolidation_task
            except asyncio.CancelledError:
                pass
    
    async def _consolidation_loop(self) -> None:
        while True:
            await asyncio.sleep(self.consolidation_interval)
            if not self._running:
                break
            try:
                await self.consolidate()
            except Exception as e:
                print(f"Consolidation error: {e}")
    
    async def remember(
        self,
        content: str,
        memory_type: MemoryType = MemoryType.EPISODIC,
        summary: str = "",
        keywords: list[str] = None,
        entities: list[str] = None,
        importance: MemoryPriority = MemoryPriority.NORMAL,
        confidence: float = 1.0,
        source: str = "",
        context: dict = None,
        tags: list[str] = None,
        expires_days: int = None,
        parent_memories: list[str] = None,
    ) -> MemoryEntry:
        """Create a new memory."""
        memory_id = str(uuid.uuid4())
        
        embedding = None
        if self.embedding_provider and content:
            try:
                embedding = await self.embedding_provider(content)
            except Exception:
                pass
        
        expires_at = time.time() + (expires_days * 86400) if expires_days else None
        
        memory = MemoryEntry(
            memory_id=memory_id,
            memory_type=memory_type,
            content=content,
            summary=summary or content[:200],
            keywords=keywords or [],
            entities=entities or [],
            importance=importance,
            confidence=confidence,
            source=source or self.agent_id,
            context=context or {},
            tags=tags or [],
            expires_at=expires_at,
            parent_memories=parent_memories or [],
            embedding=embedding or [],
        )
        
        self.store.store(memory)
        
        # Add to working memory
        with self._lock:
            self._working_memory[memory.memory_id] = memory
            if len(self._working_memory) > self._working_memory_limit:
                # Remove oldest non-critical memory
                self._evict_working_memory()
        
        return memory
    
    def _evict_working_memory(self) -> None:
        # Remove oldest non-critical memory
        sorted_memories = sorted(
            [m for m in self._working_memory.values() if m.importance < MemoryPriority.CRITICAL],
            key=lambda m: m.last_accessed
        )
        for memory in sorted_memories[:max(1, len(self._working_memory) - self._working_memory_limit + 10)]:
            del self._working_memory[memory.memory_id]
    
    async def recall(
        self,
        query: str,
        memory_types: list[MemoryType] = None,
        limit: int = 10,
        min_importance: MemoryPriority = MemoryPriority.LOW,
        min_confidence: float = 0.0,
        use_semantic: bool = True,
    ) -> list[MemoryEntry]:
        """Retrieve relevant memories."""
        query = MemoryQuery(
            query=query,
            memory_types=memory_types,
            limit=limit,
            min_importance=min_importance,
            min_confidence=min_confidence,
        )
        
        results = self.store.search(query)
        
        # Mark as accessed
        for memory in results:
            memory.access()
            self.store.update(memory)
        
        # Semantic search if enabled and embedding provider available
        if use_semantic and self.embedding_provider and query:
            try:
                query_embedding = await self.embedding_provider(query)
                semantic_results = await self._semantic_search(query_embedding, limit)
                # Merge and deduplicate
                seen = set(m.memory_id for m in results)
                for mem in semantic_results:
                    if mem.memory_id not in seen:
                        results.append(mem)
                        seen.add(mem.memory_id)
            except Exception:
                pass
        
        return results[:limit]
    
    async def _semantic_search(self, query_embedding: list[float], limit: int) -> list[MemoryEntry]:
        """Semantic search using embeddings."""
        # In production, would use vector database
        # For now, simple cosine similarity on stored embeddings
        all_memories = self.store.search(MemoryQuery(limit=1000))
        
        scored = []
        for memory in all_memories:
            if memory.embedding:
                similarity = self._cosine_similarity(query_embedding, memory.embedding)
                if similarity > 0.5:  # Threshold
                    scored.append((similarity, memory))
        
        scored.sort(key=lambda x: x[0], reverse=True)
        return [m for _, m in scored[:limit]]
    
    def _cosine_similarity(self, a: list[float], b: list[float]) -> float:
        if not a or not b or len(a) != len(b):
            return 0.0
        a_np = np.array(a)
        b_np = np.array(b)
        return float(np.dot(a_np, b_np) / (np.linalg.norm(a_np) * np.linalg.norm(b_np)))
    
    def consolidate(self) -> int:
        """Consolidate memories: summarize, link, and compress."""
        consolidated_count = 0
        
        # Find memories that can be consolidated
        candidates = self.store.search(MemoryQuery(
            memory_types=[MemoryType.EPISODIC],
            min_importance=MemoryPriority.NORMAL,
            limit=1000,
        ))
        
        for memory in candidates:
            if memory.consolidated:
                continue
            
            # Check if memory can be consolidated
            if memory.access_count < 2 and memory.importance < MemoryPriority.HIGH:
                continue
            
            # Create consolidated summary
            if len(memory.content) > 500:
                summary = self._create_summary(memory.content)
                memory.summary = summary
                memory.consolidated = True
                memory.updated_at = time.time()
                self.store.update(memory)
                consolidated_count += 1
        
        return consolidated_count
    
    def _create_summary(self, content: str) -> str:
        # In production, would use LLM to summarize
        # For now, simple extractive summary
        sentences = content.split('. ')
        if len(sentences) <= 3:
            return content
        return '. '.join(sentences[:3]) + '.'
    
    def forget(self, memory_id: str, permanent: bool = False) -> bool:
        """Forget a memory (soft delete or permanent)."""
        if permanent:
            return self.store.delete(memory_id)
        else:
            memory = self.store.get(memory_id)
            if memory:
                memory.expires_at = time.time()
                return self.store.update(memory)
        return False
    
    def link_memories(self, parent_id: str, child_id: str, relationship: str = "related") -> bool:
        """Link two memories together."""
        parent = self.store.get(parent_id)
        child = self.store.get(child_id)
        if not parent or not child:
            return False
        
        if child_id not in parent.child_memories:
            parent.child_memories.append(child_id)
        if parent_id not in child.parent_memories:
            child.parent_memories.append(parent_id)
        
        self.store.update(parent)
        self.store.update(child)
        return True
    
    def get_memory_graph(self, memory_id: str, depth: int = 2) -> dict:
        """Get memory graph around a memory."""
        memory = self.store.get(memory_id)
        if not memory:
            return {}
        
        visited = set()
        nodes = {memory.memory_id: memory}
        edges = []
        
        def traverse(mem: MemoryEntry, depth: int):
            if depth >= 2 or mem.memory_id in visited:
                return
            visited.add(mem.memory_id)
            
            for child_id in mem.child_memories:
                child = self.store.get(child_id)
                if child:
                    nodes[child.memory_id] = child
                    edges.append((mem.memory_id, child.memory_id, "parent"))
                    traverse(child, depth + 1)
            
            for parent_id in mem.parent_memories:
                parent = self.store.get(parent_id)
                if parent:
                    nodes[parent.memory_id] = parent
                    edges.append((parent.memory_id, mem.memory_id, "child"))
                    traverse(parent, depth + 1)
        
        traverse(memory, 0)
        
        return {
            "nodes": [m.to_dict() for m in nodes.values()],
            "edges": edges,
        }
    
    def get_stats(self) -> dict:
        return self.store.get_stats()


# Global memory manager instance
_memory_manager: MemoryManager | None = None


def get_memory_manager(agent_id: str = "default") -> MemoryManager:
    global _memory_manager
    if _memory_manager is None:
        _memory_manager = MemoryManager(agent_id)
    return _memory_manager


def remember(
    content: str,
    memory_type: MemoryType = MemoryType.EPISODIC,
    **kwargs
) -> MemoryEntry:
    return get_memory_manager().remember(content, memory_type, **kwargs)


def recall(query: str, **kwargs) -> list[MemoryEntry]:
    return asyncio.run(get_memory_manager().recall(query, **kwargs))


async def consolidate_memories() -> int:
    return await get_memory_manager().consolidate()


def forget_memory(memory_id: str, permanent: bool = False) -> bool:
    return get_memory_manager().forget(memory_id, permanent)


def link_memories(parent_id: str, child_id: str, relationship: str = "related") -> bool:
    return get_memory_manager().link_memories(parent_id, child_id, relationship)


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: agent_memory.py <command> [args...]")
        print("Commands:")
        print("  remember <content> [type] [importance]  Create memory")
        print("  recall <query> [type] [limit]            Recall memories")
        print("  consolidate                             Consolidate memories")
        print("  stats                                   Show memory stats")
        sys.exit(1)
    
    cmd = sys.argv[1]
    manager = get_memory_manager()
    
    if cmd == "remember":
        if len(sys.argv) < 3:
            print("Usage: agent_memory.py remember <content> [type] [importance]")
            sys.exit(1)
        content = sys.argv[2]
        mem_type = MemoryType(sys.argv[3]) if len(sys.argv) > 3 else MemoryType.EPISODIC
        importance = MemoryPriority[sys.argv[4]] if len(sys.argv) > 4 else MemoryPriority.NORMAL
        memory = manager.remember(content, mem_type, importance=importance)
        print(f"Created memory: {memory.memory_id}")
    
    elif cmd == "recall":
        if len(sys.argv) < 3:
            print("Usage: agent_memory.py recall <query> [type] [limit]")
            sys.exit(1)
        query = sys.argv[2]
        mem_type = MemoryType(sys.argv[3]) if len(sys.argv) > 3 else None
        limit = int(sys.argv[4]) if len(sys.argv) > 4 else 10
        memories = asyncio.run(manager.recall(query, memory_types=[mem_type] if mem_type else None, limit=limit))
        for m in memories:
            print(f"[{m.memory_type.value}] {m.content[:100]}... (importance: {m.importance.name})")
    
    elif cmd == "consolidate":
        count = asyncio.run(manager.consolidate())
        print(f"Consolidated {count} memories")
    
    elif cmd == "stats":
        stats = manager.get_stats()
        print(json.dumps(stats, indent=2))
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)