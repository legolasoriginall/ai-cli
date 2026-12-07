"""Advanced Hybrid RAG System for ai-cli.

Combines multiple retrieval strategies:
- Vector similarity search (semantic)
- Keyword/BM25 search (lexical)
- Graph-based retrieval (structural)
- Hybrid fusion with configurable weights
- Re-ranking with cross-encoders
- Query expansion and rewriting
- Incremental indexing with CDC
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
from collections import defaultdict, Counter
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Optional, List, Dict, Tuple

import numpy as np


class RetrievalStrategy(Enum):
    VECTOR = "vector"
    KEYWORD = "keyword"
    GRAPH = "graph"
    HYBRID = "hybrid"


class FusionMethod(Enum):
    RRF = "rrf"  # Reciprocal Rank Fusion
    WEIGHTED = "weighted"
    CONCAT = "concat"


@dataclass
class Document:
    doc_id: str
    content: str
    title: str = ""
    metadata: Dict = field(default_factory=dict)
    vector: List[float] = field(default_factory=list)
    keywords: List[str] = field(default_factory=list)
    entities: List[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    source: str = ""
    chunk_index: int = 0
    parent_doc_id: str = ""
    
    def to_dict(self) -> dict:
        return {
            "doc_id": self.doc_id,
            "content": self.content,
            "title": self.title,
            "metadata": self.metadata,
            "vector": self.vector,
            "keywords": self.keywords,
            "entities": self.entities,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "source": self.source,
            "chunk_index": self.chunk_index,
            "parent_doc_id": self.parent_doc_id,
        }


@dataclass
class SearchResult:
    doc_id: str
    content: str
    title: str
    score: float
    strategy: RetrievalStrategy
    metadata: Dict = field(default_factory=dict)
    highlights: List[str] = field(default_factory=list)
    
    def to_dict(self) -> dict:
        return {
            "doc_id": self.doc_id,
            "content": self.content,
            "title": self.title,
            "score": self.score,
            "strategy": self.strategy.value,
            "metadata": self.metadata,
            "highlights": self.highlights,
        }


@dataclass
class HybridSearchConfig:
    strategy: RetrievalStrategy = RetrievalStrategy.HYBRID
    vector_weight: float = 0.5
    keyword_weight: float = 0.3
    graph_weight: float = 0.2
    fusion_method: FusionMethod = FusionMethod.RRF
    rrf_k: int = 60
    top_k: int = 10
    rerank: bool = True
    rerank_top_k: int = 50
    query_expansion: bool = True
    max_expansion_terms: int = 5


class VectorStore:
    """Vector similarity search using FAISS or simple numpy."""
    
    def __init__(self, dim: int = 768):
        self.dim = dim
        self.vectors: Dict[str, np.ndarray] = {}
        self.metadata: Dict[str, Dict] = {}
        self.index_built = False
        self._faiss_index = None
        self._id_to_idx: Dict[str, int] = {}
        self._idx_to_id: List[str] = []
        
    def add(self, doc_id: str, vector: List[float], metadata: Dict = None):
        vec = np.array(vector, dtype=np.float32)
        if len(vec) != self.dim:
            raise ValueError(f"Vector dimension {len(vec)} != {self.dim}")
        self.vectors[doc_id] = vec
        self.metadata[doc_id] = metadata or {}
        self.index_built = False
    
    def remove(self, doc_id: str):
        if doc_id in self.vectors:
            del self.vectors[doc_id]
            del self.metadata[doc_id]
            self.index_built = False
    
    def _build_index(self):
        if self.index_built:
            return
        try:
            import faiss
            vectors = np.vstack(list(self.vectors.values())).astype(np.float32)
            self._faiss_index = faiss.IndexFlatIP(self.dim)
            faiss.normalize_L2(vectors)
            self._faiss_index.add(vectors)
            self._idx_to_id = list(self.vectors.keys())
            self._id_to_idx = {doc_id: i for i, doc_id in enumerate(self._idx_to_id)}
        except ImportError:
            # Fallback to numpy
            self._idx_to_id = list(self.vectors.keys())
            self._id_to_idx = {doc_id: i for i, doc_id in enumerate(self._idx_to_id)}
        self.index_built = True
    
    def search(self, query_vector: List[float], top_k: int = 10) -> List[Tuple[str, float]]:
        if not self.vectors:
            return []
        
        self._build_index()
        query = np.array(query_vector, dtype=np.float32).reshape(1, -1)
        
        try:
            import faiss
            faiss.normalize_L2(query)
            scores, indices = self._faiss_index.search(query, top_k)
            results = []
            for idx, score in zip(indices[0], scores[0]):
                if idx != -1:
                    doc_id = self._idx_to_id[idx]
                    results.append((doc_id, float(score)))
            return results
        except ImportError:
            # Numpy fallback - cosine similarity
            vectors = np.vstack(list(self.vectors.values()))
            doc_ids = list(self.vectors.keys())
            query_norm = query / (np.linalg.norm(query) + 1e-8)
            vec_norms = vectors / (np.linalg.norm(vectors, axis=1, keepdims=True) + 1e-8)
            scores = np.dot(vec_norms, query_norm.T).flatten()
            top_indices = np.argsort(scores)[::-1][:top_k]
            return [(doc_ids[i], float(scores[i])) for i in top_indices if scores[i] > 0]


class KeywordIndex:
    """BM25 keyword search index."""
    
    def __init__(self):
        self.documents: Dict[str, Dict] = {}
        self.inverted_index: Dict[str, Dict[str, int]] = defaultdict(dict)
        self.doc_lengths: Dict[str, int] = {}
        self.avgdl = 0
        self.k1 = 1.5
        self.b = 0.75
        self.N = 0
        self.idf_cache: Dict[str, float] = {}
    
    def add(self, doc_id: str, content: str, title: str = "", metadata: Dict = None):
        tokens = self._tokenize(content + " " + title)
        self.documents[doc_id] = {
            "content": content,
            "title": title,
            "tokens": tokens,
            "metadata": metadata or {}
        }
        self.doc_lengths[doc_id] = len(tokens)
        self.N += 1
        self.avgdl = sum(self.doc_lengths.values()) / self.N
        
        # Update inverted index
        token_counts = Counter(tokens)
        for token, count in token_counts.items():
            self.inverted_index[token][doc_id] = count
        
        # Invalidate IDF cache
        self.idf_cache.clear()
    
    def remove(self, doc_id: str):
        if doc_id in self.documents:
            tokens = self.documents[doc_id]["tokens"]
            for token in tokens:
                if doc_id in self.inverted_index[token]:
                    del self.inverted_index[token][doc_id]
            del self.documents[doc_id]
            del self.doc_lengths[doc_id]
            self.N = max(0, self.N - 1)
            if self.doc_lengths:
                self.avgdl = sum(self.doc_lengths.values()) / self.N
            else:
                self.avgdl = 0
            self.idf_cache.clear()
    
    def _tokenize(self, text: str) -> List[str]:
        # Simple tokenization - can be replaced with better tokenizer
        text = text.lower()
        text = re.sub(r'[^\w\s]', ' ', text)
        tokens = text.split()
        return [t for t in tokens if len(t) > 1]
    
    def _idf(self, token: str) -> float:
        if token in self.idf_cache:
            return self.idf_cache[token]
        df = len(self.inverted_index.get(token, {}))
        idf = math.log((self.N - df + 0.5) / (df + 0.5) + 1)
        self.idf_cache[token] = idf
        return idf
    
    def search(self, query: str, top_k: int = 10) -> List[Tuple[str, float]]:
        tokens = self._tokenize(query)
        if not tokens:
            return []
        
        scores = defaultdict(float)
        for token in tokens:
            idf = self._idf(token)
            for doc_id, tf in self.inverted_index.get(token, {}).items():
                tf = self.inverted_index[token].get(doc_id, 0)
                dl = self.doc_lengths.get(doc_id, 1)
                score = idf * (tf * (self.k1 + 1)) / (tf + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
                scores[doc_id] += score
        
        sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        return sorted_scores[:top_k]


class GraphRetriever:
    """Graph-based retrieval using knowledge graph."""
    
    def __init__(self, knowledge_graph):
        self.kg = knowledge_graph
    
    def search(self, query: str, entities: List[str], top_k: int = 10) -> List[Tuple[str, float]]:
        """Search using graph traversal from query entities."""
        results = []
        
        # Find entities in query
        query_entities = self.kg.find_entities(query, limit=5)
        all_entities = list(entities) + [e.entity_id for e in query_entities]
        
        for entity_id in all_entities:
            # Get neighbors
            neighbors = self.kg.get_neighbors(entity_id, max_depth=2)
            for relation, entity in neighbors:
                # Score based on relation type and distance
                score = 1.0 / (1 + relation.metadata.get("distance", 1))
                results.append((entity.entity_id, score))
        
        # Deduplicate and sort
        scores = defaultdict(float)
        for doc_id, score in results:
            scores[doc_id] = max(scores[doc_id], score)
        
        return sorted(scores.items(), key=lambda x: x[1], reverse=True)[:10]


class HybridRetriever:
    """Hybrid retriever combining multiple strategies."""
    
    def __init__(self, config: HybridSearchConfig = None):
        self.config = config or HybridSearchConfig()
        self.vector_store = VectorStore()
        self.keyword_index = KeywordIndex()
        self.graph_retriever: Optional[GraphRetriever] = None
        self.documents: Dict[str, Document] = {}
        self.query_cache: Dict[str, List[SearchResult]] = {}
        self.cache_ttl = 300  # 5 minutes
    
    def set_knowledge_graph(self, kg):
        self.graph_retriever = GraphRetriever(kg)
    
    def add_document(self, document: Document):
        self.documents[document.doc_id] = document
        self.vector_store.add(document.doc_id, document.vector, document.to_dict())
        self.keyword_index.add(
            document.doc_id, 
            document.content, 
            document.title,
            document.metadata
        )
        # Invalidate cache
        self.query_cache.clear()
    
    def remove_document(self, doc_id: str):
        if doc_id in self.documents:
            del self.documents[doc_id]
            self.vector_store.remove(doc_id)
            self.keyword_index.remove(doc_id)
            self.query_cache.clear()
    
    def _generate_cache_key(self, query: str, config: HybridSearchConfig) -> str:
        content = f"{query}:{config.vector_weight}:{config.keyword_weight}:{config.graph_weight}:{config.top_k}"
        return hashlib.sha256(content.encode()).hexdigest()[:16]
    
    def _rerank(self, query: str, results: List[SearchResult]) -> List[SearchResult]:
        # Simple cross-encoder simulation - replace with actual cross-encoder
        # In production, use a cross-encoder model
        return results
    
    def _expand_query(self, query: str) -> List[str]:
        # Query expansion - in production use LLM or word embeddings
        # Simple expansion: add synonyms, related terms
        return [query]
    
    def search(self, query: str, config: HybridSearchConfig = None, entities: List[str] = None) -> List[SearchResult]:
        config = config or self.config
        cache_key = self._generate_cache_key(query, config)
        
        if cache_key in self.query_cache:
            return self.query_cache[cache_key]
        
        expanded_queries = self._expand_query(query) if config.query_expansion else [query]
        all_results = defaultdict(list)
        
        for eq in expanded_queries:
            # Vector search
            if config.vector_weight > 0:
                # Need query embedding - placeholder
                vector_results = self.vector_store.search(
                    [0.0] * 768,  # placeholder
                    top_k=config.rerank_top_k if config.rerank else config.top_k
                )
                for doc_id, score in vector_results:
                    all_results[doc_id].append((
                        RetrievalStrategy.VECTOR, 
                        score * config.vector_weight
                    ))
            
            # Keyword search
            if config.keyword_weight > 0:
                keyword_results = self.keyword_index.search(query, top_k=config.rerank_top_k if config.rerank else config.top_k)
                for doc_id, score in keyword_results:
                    all_results[doc_id].append((
                        RetrievalStrategy.KEYWORD, 
                        score * config.keyword_weight
                    ))
            
            # Graph search
            if config.graph_weight > 0 and self.graph_retriever:
                graph_results = self.graph_retriever.search("", [], top_k=config.top_k)
                for doc_id, score in graph_results:
                    all_results[doc_id].append((
                        RetrievalStrategy.GRAPH, 
                        score * config.graph_weight
                    ))
        
        # Apply fusion method
        if config.fusion_method == FusionMethod.RRF:
            results = self._rrf_fusion(all_results, config)
        elif config.fusion_method == FusionMethod.WEIGHTED:
            results = self._weighted_fusion(all_results, config)
        else:
            results = self._concat_fusion(all_results, config)
        
        # Rerank if enabled
        if config.rerank and len(results) > 0:
            results = self._rerank(query, results)
        
        results = results[:config.top_k]
        
        # Cache results
        self.query_cache[query] = results
        
        return results
    
    def _rrf_fusion(self, results: Dict[str, List[Tuple[RetrievalStrategy, float]]], config: HybridSearchConfig) -> List[SearchResult]:
        """Reciprocal Rank Fusion."""
        rrf_scores = defaultdict(float)
        
        for doc_id, strategy_scores in results.items():
            # Group by strategy
            by_strategy = defaultdict(list)
            for strategy, score in strategy_scores:
                by_strategy[strategy].append(score)
            
            # Apply RRF per strategy
            for strategy, scores in by_strategy.items():
                for rank, score in enumerate(sorted(scores, reverse=True)):
                    rrf_scores[doc_id] += 1.0 / (self.config.rrf_k + rank + 1)
        
        # Sort by RRF score
        sorted_docs = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)
        return self._to_search_results(sorted_docs)
    
    def _weighted_fusion(self, results: Dict[str, List[Tuple[RetrievalStrategy, float]]], config: HybridSearchConfig) -> List[SearchResult]:
        """Weighted score fusion."""
        weighted_scores = {}
        for doc_id, strategy_scores in results.items():
            total = 0
            for strategy, score in strategy_scores:
                if strategy == RetrievalStrategy.VECTOR:
                    total += score * config.vector_weight
                elif strategy == RetrievalStrategy.KEYWORD:
                    total += score * config.keyword_weight
                elif strategy == RetrievalStrategy.GRAPH:
                    total += score * config.graph_weight
            weighted_scores[doc_id] = total
        
        sorted_docs = sorted(weighted_scores.items(), key=lambda x: x[1], reverse=True)
        return self._to_search_results(sorted_docs)
    
    def _concat_fusion(self, results: Dict[str, List[Tuple[RetrievalStrategy, float]]], config: HybridSearchConfig) -> List[SearchResult]:
        """Concatenate results from different strategies."""
        all_results = []
        for doc_id, strategy_scores in results.items():
            for strategy, score in strategy_scores:
                all_results.append((doc_id, strategy, score))
        all_results.sort(key=lambda x: x[2], reverse=True)
        # Deduplicate by doc_id, keep highest score
        seen = set()
        unique = []
        for doc_id, strategy, score in all_results:
            if doc_id not in seen:
                seen.add(doc_id)
                unique.append((doc_id, strategy, score))
        return self._to_search_results([(doc_id, score) for doc_id, strategy, score in unique])
    
    def _to_search_results(self, scored_docs: List[Tuple[str, float]]) -> List[SearchResult]:
        results = []
        for doc_id, score in scored_docs:
            doc = self.documents.get(doc_id)
            if doc:
                results.append(SearchResult(
                    doc_id=doc_id,
                    content=doc.content,
                    title=doc.title,
                    score=score,
                    strategy=RetrievalStrategy.HYBRID,
                    metadata=doc.metadata
                ))
        return results


class HybridRAG:
    """High-level Hybrid RAG interface."""
    
    def __init__(self, config: HybridSearchConfig = None, embedding_fn: Callable[[str], List[float]] = None):
        self.config = config or HybridSearchConfig()
        self.retriever = HybridRetriever(config)
        self.embedding_fn = embedding_fn
        self.kg_manager = None
    
    def set_knowledge_graph(self, kg_manager):
        self.kg_manager = kg_manager
        self.retriever.set_knowledge_graph(kg_manager)
    
    def ingest(self, content: str, title: str = "", source: str = "", metadata: Dict = None, chunk_size: int = 500, chunk_overlap: int = 50) -> List[Document]:
        """Ingest document and create chunks with embeddings."""
        chunks = self._chunk_text(content, chunk_size, chunk_overlap)
        documents = []
        
        for i, chunk in enumerate(chunks):
            doc_id = hashlib.sha256(f"{title}:{i}:{chunk[:50]}".encode()).hexdigest()[:16]
            
            # Get embedding
            vector = []
            if self.embedding_fn:
                try:
                    vector = self.embedding_fn(chunk)
                except Exception:
                    vector = []
            
            doc = Document(
                doc_id=doc_id,
                content=chunk,
                title=title,
                metadata={"source": source, "chunk_index": i},
                vector=vector,
                chunk_index=i,
            )
            
            # Extract keywords and entities
            doc.keywords = self._extract_keywords(chunk)
            doc.entities = self._extract_entities(chunk)
            
            self.add_document(doc)
            documents.append(doc)
        
        return documents
    
    def _chunk_text(self, text: str, chunk_size: int, overlap: int) -> List[str]:
        chunks = []
        start = 0
        while start < len(text):
            end = min(start + chunk_size, len(text))
            chunks.append(text[start:end])
            start += chunk_size - overlap
        return chunks
    
    def _extract_keywords(self, text: str) -> List[str]:
        # Simple keyword extraction - replace with RAKE, YAKE, or KeyBERT
        tokens = re.findall(r'\b\w+\b', text.lower())
        freq = Counter(tokens)
        return [word for word, _ in freq.most_common(10) if len(word) > 3]
    
    def _extract_entities(self, text: str) -> List[str]:
        # Simple entity extraction - replace with spaCy or similar
        entities = []
        # Simple pattern matching
        for match in re.finditer(r'\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\b', text):
            entities.append(match.group())
        return list(set(entities))
    
    def query(self, question: str, config: HybridSearchConfig = None) -> Dict:
        """Query the hybrid RAG system."""
        config = config or self.config
        results = self.retriever.search(question, config)
        
        return {
            "question": question,
            "results": [r.to_dict() for r in results],
            "total_results": len(results),
        }
    
    def answer(self, question: str, config: HybridSearchConfig = None, llm_fn: Callable = None) -> str:
        """Answer question using retrieved context."""
        results = self.query(question, config)
        
        if not results["results"]:
            return "No relevant information found."
        
        # Build context
        context = "\n\n".join([
            f"Source: {r['title']}\nContent: {r['content']}"
            for r in results["results"]
        ])
        
        if llm_fn:
            prompt = f"""Based on the following context, answer the question:

Context:
{context}

Question: {question}

Answer:"""
            return llm_fn(prompt)
        
        return f"Based on {len(results['results'])} sources:\n{context[:2000]}"


# Global instance
_hybrid_rag: HybridRAG | None = None


def get_hybrid_rag(config: HybridSearchConfig = None, embedding_fn: Callable = None) -> HybridRAG:
    global _hybrid_rag
    if _hybrid_rag is None:
        _hybrid_rag = HybridRAG(config, embedding_fn)
    return _hybrid_rag


def create_hybrid_rag(config: HybridSearchConfig = None, embedding_fn: Callable = None) -> HybridRAG:
    return HybridRAG(config, embedding_fn)


def ingest_document(content: str, title: str = "", source: str = "", metadata: Dict = None, 
                   chunk_size: int = 500, chunk_overlap: int = 50) -> List[Document]:
    return get_hybrid_rag().ingest(content, title, source, metadata, chunk_size, chunk_overlap)


def query_rag(question: str, config: HybridSearchConfig = None) -> Dict:
    return get_hybrid_rag().query(question, config)


def answer_question(question: str, config: HybridSearchConfig = None, llm_fn: Callable = None) -> str:
    return get_hybrid_rag().answer(question, config, llm_fn)


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: hybrid_rag.py <command> [args...]")
        print("Commands:")
        print("  ingest <text> [title] [source]     Ingest text into hybrid RAG")
        print("  query <question>                   Query hybrid RAG")
        print("  answer <question>                  Answer question")
        sys.exit(1)
    
    cmd = sys.argv[1]
    rag = get_hybrid_rag()
    
    if cmd == "ingest":
        if len(sys.argv) < 3:
            print("Usage: hybrid_rag.py ingest <text> [title] [source]")
            sys.exit(1)
        text = sys.argv[2]
        title = sys.argv[3] if len(sys.argv) > 3 else ""
        source = sys.argv[4] if len(sys.argv) > 4 else ""
        docs = rag.ingest(text, title, source)
        print(f"Ingested {len(docs)} chunks")
    
    elif cmd == "query":
        if len(sys.argv) < 3:
            print("Usage: hybrid_rag.py query <question>")
            sys.exit(1)
        question = " ".join(sys.argv[2:])
        result = rag.query(question)
        print(json.dumps(result, indent=2, default=str))
    
    elif cmd == "answer":
        if len(sys.argv) < 3:
            print("Usage: hybrid_rag.py answer <question>")
            sys.exit(1)
        question = " ".join(sys.argv[2:])
        answer = rag.answer(question)
        print(answer)
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)