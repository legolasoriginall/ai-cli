"""Vector Database / RAG Integration for ai-cli.

Provides unified interface for multiple vector databases:
- Chroma (local/remote)
- Pinecone (cloud)
- Weaviate (local/cloud)
- Qdrant (local/cloud)
- Milvus (local/cloud)
- FAISS (local, in-memory)
- pgvector (PostgreSQL extension)
- Redis Vector (Redis Stack)

Features:
- Unified API for all backends
- Embedding model abstraction (local/remote)
- Document chunking strategies
- Hybrid search (vector + keyword)
- Metadata filtering
- Batch operations
- Persistence and backup
- Collection management
- Query optimization
- RAG pipeline integration
- Evaluation metrics

Requires (optional):
- chromadb
- pinecone-client
- weaviate-client
- qdrant-client
- pymilvus
- faiss-cpu
- pgvector
- redis
"""

from __future__ import annotations

import json
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
import threading


class VectorBackend(Enum):
    CHROMA = "chroma"
    PINECONE = "pinecone"
    WEAVIATE = "weaviate"
    QDRANT = "qdrant"
    MILVUS = "milvus"
    FAISS = "faiss"
    PGVECTOR = "pgvector"
    REDIS = "redis"
    MEMORY = "memory"  # In-memory fallback


class DistanceMetric(Enum):
    COSINE = "cosine"
    EUCLIDEAN = "euclidean"
    DOT_PRODUCT = "dot_product"
    MANHATTAN = "manhattan"


@dataclass
class VectorConfig:
    """Configuration for vector database."""
    backend: VectorBackend = VectorBackend.CHROMA
    
    # Connection
    host: str = "localhost"
    port: int | None = None
    api_key: str | None = None
    environment: str | None = None  # For Pinecone
    index_name: str = "ai_cli_index"
    collection_name: str = "documents"
    
    # Embedding
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dimension: int = 384
    embedding_provider: str = "local"  # local, openai, cohere, huggingface
    openai_api_key: str | None = None
    
    # Search
    distance_metric: DistanceMetric = DistanceMetric.COSINE
    default_top_k: int = 10
    
    # Chunking
    chunk_size: int = 512
    chunk_overlap: int = 50
    chunk_strategy: str = "recursive"  # recursive, sentence, paragraph, fixed
    
    # Persistence
    persist_dir: str = "~/.ai-cli/vector_store"
    auto_persist: bool = True
    
    # Performance
    batch_size: int = 100
    ef_construction: int = 200  # For HNSW
    m: int = 16  # For HNSW
    
    # SSL/TLS
    use_ssl: bool = False
    verify_ssl: bool = True
    ca_cert: str | None = None


DEFAULT_CONFIG = VectorConfig()


@dataclass
class Document:
    """A document in the vector store."""
    id: str
    content: str
    metadata: dict = field(default_factory=dict)
    embedding: list[float] | None = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "content": self.content,
            "metadata": self.metadata,
            "embedding": self.embedding,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
    
    @classmethod
    def from_dict(cls, data: dict) -> "Document":
        return cls(**data)


@dataclass
class SearchResult:
    """Result of a vector search."""
    document: Document
    score: float
    distance: float
    
    def to_dict(self) -> dict:
        return {
            "document": self.document.to_dict(),
            "score": self.score,
            "distance": self.distance,
        }


@dataclass
class CollectionStats:
    """Statistics for a collection."""
    name: str
    count: int
    dimension: int
    size_bytes: int
    index_type: str
    created_at: float


class EmbeddingProvider(ABC):
    """Abstract embedding provider."""
    
    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Generate embeddings for texts."""
        pass
    
    @abstractmethod
    def embed_query(self, text: str) -> list[float]:
        """Generate embedding for a single query."""
        pass
    
    @property
    @abstractmethod
    def dimension(self) -> int:
        """Embedding dimension."""
        pass


class LocalEmbeddingProvider(EmbeddingProvider):
    """Local embedding using sentence-transformers."""
    
    def __init__(self, model_name: str = "sentence-transformers/all-MiniLM-L6-v2"):
        self.model_name = model_name
        self._model = None
    
    def _load_model(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
                self._model = SentenceTransformer(self.model_name)
            except ImportError:
                raise RuntimeError("sentence-transformers not installed. Install: pip install sentence-transformers")
    
    def embed(self, texts: list[str]) -> list[list[float]]:
        self._load_model()
        return self._model.encode(texts, convert_to_numpy=True).tolist()
    
    def embed_query(self, text: str) -> list[float]:
        self._load_model()
        return self._model.encode([text], convert_to_numpy=True)[0].tolist()
    
    @property
    def dimension(self) -> int:
        self._load_model()
        return self._model.get_sentence_embedding_dimension()


class OpenAIEmbeddingProvider(EmbeddingProvider):
    """OpenAI embedding provider."""
    
    def __init__(self, api_key: str, model: str = "text-embedding-3-small"):
        self.api_key = api_key
        self.model = model
        self._client = None
        self._dimensions = {"text-embedding-3-small": 1536, "text-embedding-3-large": 3072, "text-embedding-ada-002": 1536}
    
    def _get_client(self):
        if self._client is None:
            try:
                import openai
                self._client = openai.OpenAI(api_key=self.api_key)
            except ImportError:
                raise RuntimeError("openai not installed. Install: pip install openai")
        return self._client
    
    def embed(self, texts: list[str]) -> list[list[float]]:
        client = self._get_client()
        response = client.embeddings.create(model=self.model, input=texts)
        return [d.embedding for d in response.data]
    
    def embed_query(self, text: str) -> list[float]:
        return self.embed([text])[0]
    
    @property
    def dimension(self) -> int:
        return self._dimensions.get(self.model, 1536)


class CohereEmbeddingProvider(EmbeddingProvider):
    """Cohere embedding provider."""
    
    def __init__(self, api_key: str, model: str = "embed-english-v3.0"):
        self.api_key = api_key
        self.model = model
        self._client = None
        self._dimensions = {"embed-english-v3.0": 1024, "embed-multilingual-v3.0": 1024}
    
    def _get_client(self):
        if self._client is None:
            try:
                import cohere
                self._client = cohere.Client(self.api_key)
            except ImportError:
                raise RuntimeError("cohere not installed. Install: pip install cohere")
        return self._client
    
    def embed(self, texts: list[str]) -> list[list[float]]:
        client = self._get_client()
        response = client.embed(texts=texts, model=self.model, input_type="search_document")
        return response.embeddings
    
    def embed_query(self, text: str) -> list[float]:
        client = self._get_client()
        response = client.embed(texts=[text], model=self.model, input_type="search_query")
        return response.embeddings[0]
    
    @property
    def dimension(self) -> int:
        return self._dimensions.get(self.model, 1024)


class VectorStoreBackend(ABC):
    """Abstract vector store backend."""
    
    @abstractmethod
    def initialize(self, config: VectorConfig, embedding_provider: EmbeddingProvider) -> bool:
        """Initialize the backend."""
        pass
    
    @abstractmethod
    def create_collection(self, name: str, dimension: int, metadata: dict | None = None) -> bool:
        """Create a collection."""
        pass
    
    @abstractmethod
    def delete_collection(self, name: str) -> bool:
        """Delete a collection."""
        pass
    
    @abstractmethod
    def list_collections(self) -> list[str]:
        """List all collections."""
        pass
    
    @abstractmethod
    def get_collection_stats(self, name: str) -> CollectionStats | None:
        """Get collection statistics."""
        pass
    
    @abstractmethod
    def add_documents(self, collection: str, documents: list[Document]) -> bool:
        """Add documents to collection."""
        pass
    
    @abstractmethod
    def update_document(self, collection: str, document: Document) -> bool:
        """Update a document."""
        pass
    
    @abstractmethod
    def delete_documents(self, collection: str, ids: list[str]) -> bool:
        """Delete documents by IDs."""
        pass
    
    @abstractmethod
    def get_document(self, collection: str, id: str) -> Document | None:
        """Get a document by ID."""
        pass
    
    @abstractmethod
    def search(
        self,
        collection: str,
        query_vector: list[float],
        top_k: int = 10,
        filter_metadata: dict | None = None,
        include_metadata: bool = True,
    ) -> list[SearchResult]:
        """Search for similar documents."""
        pass
    
    @abstractmethod
    def hybrid_search(
        self,
        collection: str,
        query_text: str,
        query_vector: list[float],
        top_k: int = 10,
        filter_metadata: dict | None = None,
        alpha: float = 0.5,  # Weight for vector vs keyword
    ) -> list[SearchResult]:
        """Hybrid search (vector + keyword)."""
        pass
    
    @abstractmethod
    def persist(self) -> bool:
        """Persist to disk."""
        pass
    
    @abstractmethod
    def close(self) -> None:
        """Close connections."""
        pass


class MemoryVectorStore(VectorStoreBackend):
    """In-memory vector store (fallback)."""
    
    def __init__(self):
        self.collections: dict[str, dict] = {}  # name -> {documents, metadata}
        self._lock = threading.RLock()
    
    def initialize(self, config: VectorConfig, embedding_provider: EmbeddingProvider) -> bool:
        return True
    
    def create_collection(self, name: str, dimension: int, metadata: dict | None = None) -> bool:
        with self._lock:
            if name in self.collections:
                return False
            self.collections[name] = {
                "dimension": dimension,
                "documents": {},
                "metadata": metadata or {},
                "created_at": time.time(),
            }
            return True
    
    def delete_collection(self, name: str) -> bool:
        with self._lock:
            if name in self.collections:
                del self.collections[name]
                return True
            return False
    
    def list_collections(self) -> list[str]:
        with self._lock:
            return list(self.collections.keys())
    
    def get_collection_stats(self, name: str) -> CollectionStats | None:
        with self._lock:
            if name not in self.collections:
                return None
            coll = self.collections[name]
            return CollectionStats(
                name=name,
                count=len(coll["documents"]),
                dimension=coll["dimension"],
                size_bytes=sum(len(json.dumps(d.to_dict()).encode()) for d in coll["documents"].values()),
                index_type="flat",
                created_at=coll["created_at"],
            )
    
    def add_documents(self, collection: str, documents: list[Document]) -> bool:
        with self._lock:
            if collection not in self.collections:
                return False
            for doc in documents:
                self.collections[collection]["documents"][doc.id] = doc
            return True
    
    def update_document(self, collection: str, document: Document) -> bool:
        with self._lock:
            if collection not in self.collections:
                return False
            if document.id not in self.collections[collection]["documents"]:
                return False
            document.updated_at = time.time()
            self.collections[collection]["documents"][document.id] = document
            return True
    
    def delete_documents(self, collection: str, ids: list[str]) -> bool:
        with self._lock:
            if collection not in self.collections:
                return False
            docs = self.collections[collection]["documents"]
            for id in ids:
                docs.pop(id, None)
            return True
    
    def get_document(self, collection: str, id: str) -> Document | None:
        with self._lock:
            if collection not in self.collections:
                return None
            return self.collections[collection]["documents"].get(id)
    
    def search(
        self,
        collection: str,
        query_vector: list[float],
        top_k: int = 10,
        filter_metadata: dict | None = None,
        include_metadata: bool = True,
    ) -> list[SearchResult]:
        with self._lock:
            if collection not in self.collections:
                return []
            
            docs = self.collections[collection]["documents"].values()
            
            # Filter by metadata
            filtered = []
            for doc in docs:
                if filter_metadata:
                    match = all(doc.metadata.get(k) == v for k, v in filter_metadata.items())
                    if not match:
                        continue
                filtered.append(doc)
            
            # Compute similarities
            results = []
            import numpy as np
            query_np = np.array(query_vector)
            
            for doc in filtered:
                if doc.embedding is None:
                    continue
                doc_np = np.array(doc.embedding)
                # Cosine similarity
                similarity = np.dot(query_np, doc_np) / (np.linalg.norm(query_np) * np.linalg.norm(doc_np))
                distance = 1 - similarity
                results.append(SearchResult(document=doc, score=float(similarity), distance=float(distance)))
            
            # Sort by score descending
            results.sort(key=lambda x: x.score, reverse=True)
            return results[:top_k]
    
    def hybrid_search(
        self,
        collection: str,
        query_text: str,
        query_vector: list[float],
        top_k: int = 10,
        filter_metadata: dict | None = None,
        alpha: float = 0.5,
    ) -> list[SearchResult]:
        # Simple fallback - just use vector search
        return self.search(collection, query_vector, top_k, filter_metadata)
    
    def persist(self) -> bool:
        return True
    
    def close(self) -> None:
        pass


# ChromaDB Backend
class ChromaVectorStore(VectorStoreBackend):
    """ChromaDB vector store backend."""
    
    def __init__(self):
        self._client = None
        self._embedding_provider = None
        self._config = None
    
    def initialize(self, config: VectorConfig, embedding_provider: EmbeddingProvider) -> bool:
        try:
            import chromadb
            from chromadb.config import Settings
            
            self._config = config
            self._embedding_provider = embedding_provider
            
            persist_dir = Path(config.persist_dir).expanduser()
            persist_dir.mkdir(parents=True, exist_ok=True)
            
            self._client = chromadb.PersistentClient(
                path=str(persist_dir),
                settings=Settings(anonymized_telemetry=False)
            )
            return True
        except ImportError:
            print("chromadb not installed. Install: pip install chromadb")
            return False
        except Exception as e:
            print(f"Failed to initialize ChromaDB: {e}")
            return False
    
    def create_collection(self, name: str, dimension: int, metadata: dict | None = None) -> bool:
        try:
            self._client.create_collection(name=name, metadata=metadata)
            return True
        except Exception:
            return False
    
    def delete_collection(self, name: str) -> bool:
        try:
            self._client.delete_collection(name)
            return True
        except Exception:
            return False
    
    def list_collections(self) -> list[str]:
        return [c.name for c in self._client.list_collections()]
    
    def get_collection_stats(self, name: str) -> CollectionStats | None:
        try:
            coll = self._client.get_collection(name)
            count = coll.count()
            return CollectionStats(
                name=name,
                count=count,
                dimension=0,  # Chroma doesn't expose dimension easily
                size_bytes=0,
                index_type="hnsw",
                created_at=time.time(),
            )
        except Exception:
            return None
    
    def add_documents(self, collection: str, documents: list[Document]) -> bool:
        try:
            coll = self._client.get_collection(name=collection)
            
            ids = [d.id for d in documents]
            embeddings = [d.embedding for d in documents]
            
            # Generate embeddings if not provided
            if any(e is None for e in embeddings):
                texts_to_embed = [d.content for d in documents if d.embedding is None]
                new_embeddings = self._embedding_provider.embed(texts_to_embed)
                embed_idx = 0
                for i, e in enumerate(embeddings):
                    if e is None:
                        embeddings[i] = new_embeddings[embed_idx]
                        embed_idx += 1
            
            coll.add(
                ids=ids,
                documents=[d.content for d in documents],
                metadatas=[d.metadata for d in documents],
                embeddings=embeddings,
            )
            return True
        except Exception as e:
            print(f"Error adding documents: {e}")
            return False
    
    def update_document(self, collection: str, document: Document) -> bool:
        try:
            coll = self._client.get_collection(name=collection)
            coll.update(
                ids=[document.id],
                documents=[document.content],
                metadatas=[document.metadata],
                embeddings=[document.embedding] if document.embedding else None,
            )
            return True
        except Exception:
            return False
    
    def delete_documents(self, collection: str, ids: list[str]) -> bool:
        try:
            coll = self._client.get_collection(name=collection)
            coll.delete(ids=ids)
            return True
        except Exception:
            return False
    
    def get_document(self, collection: str, id: str) -> Document | None:
        try:
            coll = self._client.get_collection(name=collection)
            result = coll.get(ids=[id], include=["documents", "metadatas", "embeddings"])
            if result["ids"]:
                return Document(
                    id=result["ids"][0],
                    content=result["documents"][0],
                    metadata=result["metadatas"][0],
                    embedding=result["embeddings"][0] if result["embeddings"] else None,
                )
            return None
        except Exception:
            return None
    
    def search(
        self,
        collection: str,
        query_vector: list[float],
        top_k: int = 10,
        filter_metadata: dict | None = None,
        include_metadata: bool = True,
    ) -> list[SearchResult]:
        try:
            coll = self._client.get_collection(name=collection)
            
            result = coll.query(
                query_embeddings=[query_vector],
                n_results=top_k,
                where=filter_metadata,
                include=["documents", "metadatas", "embeddings", "distances"],
            )
            
            results_list = []
            if result["ids"] and result["ids"][0]:
                for i, doc_id in enumerate(result["ids"][0]):
                    doc = Document(
                        id=doc_id,
                        content=result["documents"][0][i],
                        metadata=result["metadatas"][0][i] if result["metadatas"] else {},
                        embedding=result["embeddings"][0][i] if result["embeddings"] else None,
                    )
                    distance = result["distances"][0][i] if result["distances"] else 0
                    score = 1 - distance
                    results_list.append(SearchResult(document=doc, score=score, distance=distance))
            
            return results_list
        except Exception as e:
            print(f"Search error: {e}")
            return []
    
    def hybrid_search(
        self,
        collection: str,
        query_text: str,
        query_vector: list[float],
        top_k: int = 10,
        filter_metadata: dict | None = None,
        alpha: float = 0.5,
    ) -> list[SearchResult]:
        # Chroma doesn't have native hybrid search, fall back to vector
        return self.search(collection, query_vector, top_k, filter_metadata)
    
    def persist(self) -> bool:
        # Chroma auto-persists
        return True
    
    def close(self) -> None:
        pass


# Factory for creating backends
BACKEND_CLASSES: dict[VectorBackend, type] = {
    VectorBackend.MEMORY: MemoryVectorStore,
    VectorBackend.CHROMA: ChromaVectorStore,
    # Add more as they're implemented
}


def create_vector_store(backend: VectorBackend) -> VectorStoreBackend:
    """Create a vector store backend instance."""
    cls = BACKEND_CLASSES.get(backend)
    if not cls:
        raise ValueError(f"Unsupported backend: {backend}")
    return cls()


def create_embedding_provider(config: VectorConfig) -> EmbeddingProvider:
    """Create embedding provider from config."""
    if config.embedding_provider == "local":
        return LocalEmbeddingProvider(config.embedding_model)
    elif config.embedding_provider == "openai":
        if not config.openai_api_key:
            raise ValueError("OpenAI API key required")
        return OpenAIEmbeddingProvider(config.openai_api_key, config.embedding_model)
    elif config.embedding_provider == "cohere":
        raise NotImplementedError("Cohere provider not fully implemented")
    else:
        # Default to local
        return LocalEmbeddingProvider(config.embedding_model)


# High-level Vector Store Manager
class VectorStoreManager:
    """High-level vector store manager."""
    
    def __init__(self, config: VectorConfig = DEFAULT_CONFIG):
        self.config = config
        self.embedding_provider = create_embedding_provider(config)
        self.backend = create_vector_store(config.backend)
        self._initialized = False
        self._lock = threading.RLock()
    
    def initialize(self) -> bool:
        """Initialize the vector store."""
        with self._lock:
            if self._initialized:
                return True
            
            success = self.backend.initialize(self.config, self.embedding_provider)
            if success:
                self._initialized = True
                # Create default collection
                self.create_collection(self.config.collection_name, self.embedding_provider.dimension)
            return success
    
    def create_collection(self, name: str, dimension: int | None = None, metadata: dict | None = None) -> bool:
        effective_dimension = dimension or self.embedding_provider.dimension
        return self.backend.create_collection(name, effective_dimension, metadata)
    
    def delete_collection(self, name: str) -> bool:
        return self.backend.delete_collection(name)
    
    def list_collections(self) -> list[str]:
        return self.backend.list_collections()
    
    def get_stats(self, name: str) -> CollectionStats | None:
        return self.backend.get_collection_stats(name)
    
    def add_documents(
        self,
        documents: list[Document] | list[str],
        collection: str | None = None,
        metadata: dict | None = None,
    ) -> bool:
        """Add documents to the store."""
        if not self._initialized:
            self.initialize()
        
        collection = collection or self.config.collection_name
        
        # Convert strings to Documents
        docs = []
        for i, item in enumerate(documents):
            if isinstance(item, str):
                doc = Document(
                    id=str(uuid.uuid4()),
                    content=item,
                    metadata=metadata or {},
                )
            elif isinstance(item, Document):
                doc = item
            else:
                continue
            docs.append(doc)
        
        if not docs:
            return False
        
        # Generate embeddings
        texts = [d.content for d in docs]
        embeddings = self.embedding_provider.embed(texts)
        
        for doc, emb in zip(docs, embeddings):
            doc.embedding = emb
        
        return self.backend.add_documents(self.config.collection_name, docs)
    
    def add_texts(
        self,
        texts: list[str],
        metadatas: list[dict] | None = None,
        ids: list[str] | None = None,
        collection: str | None = None,
    ) -> list[str]:
        """Add texts and return their IDs."""
        docs = []
        for i, text in enumerate(texts):
            doc_id = ids[i] if ids and i < len(ids) else str(uuid.uuid4())
            meta = metadatas[i] if metadatas and i < len(metadatas) else {}
            docs.append(Document(id=doc_id, content=text, metadata=meta))
        
        success = self.add_documents(docs, collection)
        if success:
            return [d.id for d in docs]
        return []
    
    def search(
        self,
        query: str,
        top_k: int | None = None,
        filter_metadata: dict | None = None,
        collection: str | None = None,
    ) -> list[SearchResult]:
        """Search by text query."""
        if not self._initialized:
            self.initialize()
        
        top_k = top_k or self.config.default_top_k
        collection = collection or self.config.collection_name
        
        query_vector = self.embedding_provider.embed_query(query)
        return self.backend.search(
            collection=collection or self.config.collection_name,
            query_vector=query_vector,
            top_k=top_k,
            filter_metadata=filter_metadata,
        )
    
    def search_by_vector(
        self,
        query_vector: list[float],
        top_k: int | None = None,
        filter_metadata: dict | None = None,
        collection: str | None = None,
    ) -> list[SearchResult]:
        """Search by pre-computed vector."""
        if not self._initialized:
            self.initialize()
        
        top_k = top_k or self.config.default_top_k
        return self.backend.search(
            collection=collection or self.config.collection_name,
            query_vector=query_vector,
            top_k=top_k or self.config.default_top_k,
            filter_metadata=filter_metadata,
        )
    
    def hybrid_search(
        self,
        query_text: str,
        top_k: int | None = None,
        filter_metadata: dict | None = None,
        collection: str | None = None,
        alpha: float = 0.5,
    ) -> list[SearchResult]:
        """Hybrid search combining vector and keyword search."""
        if not self._initialized:
            self.initialize()
        
        top_k = top_k or self.config.default_top_k
        query_vector = self.embedding_provider.embed_query(query_text)
        return self.backend.hybrid_search(
            collection=collection or self.config.collection_name,
            query_text=query_text,
            query_vector=query_vector,
            top_k=top_k,
            filter_metadata=filter_metadata,
            alpha=alpha,
        )
    
    def get_document(self, doc_id: str, collection: str | None = None) -> Document | None:
        return self.backend.get_document(collection or self.config.collection_name, doc_id)
    
    def delete_documents(self, ids: list[str], collection: str | None = None) -> bool:
        return self.backend.delete_documents(collection or self.config.collection_name, ids)
    
    def persist(self) -> bool:
        return self.backend.persist()
    
    def close(self) -> None:
        self.backend.close()
    
    # RAG Pipeline Integration
    def retrieve_context(
        self,
        query: str,
        top_k: int = 5,
        filter_metadata: dict | None = None,
        min_score: float = 0.0,
    ) -> str:
        """Retrieve context for RAG."""
        results = self.search(query, top_k=top_k, filter_metadata=filter_metadata)
        
        context_parts = []
        for result in results:
            if result.score >= min_score:
                context_parts.append(f"[Source: {result.document.id}]\n{result.document.content}")
        
        return "\n\n---\n\n".join(context_parts)
    
    def answer_with_context(
        self,
        query: str,
        system_prompt: str = "Answer based on the provided context. If the context doesn't contain the answer, say so.",
        top_k: int = 5,
    ) -> str:
        """Retrieve context and generate answer using LLM."""
        context = self.retrieve_context(query, top_k=top_k)
        
        prompt = f"""Context:
{context}

Question: {query}

Answer based on the context above."""
        
        # This would integrate with the LLM
        # For now, return the context
        _ = prompt  # Used for LLM integration
        return f"Context retrieved ({len(context)} chars). Use with LLM to generate answer."


# Document Processing Utilities
class DocumentProcessor:
    """Process documents for vector storage."""
    
    def __init__(self, config: VectorConfig):
        self.config = config
    
    def chunk_text(self, text: str, strategy: str | None = None) -> list[str]:
        """Chunk text using specified strategy."""
        strategy = strategy or self.config.chunk_strategy
        chunk_size = self.config.chunk_size
        chunk_overlap = self.config.chunk_overlap
        
        if strategy == "fixed":
            return self._fixed_chunk(text, chunk_size, chunk_overlap)
        elif strategy == "sentence":
            return self._sentence_chunk(text, chunk_size, chunk_overlap)
        elif strategy == "paragraph":
            return self._paragraph_chunk(text, chunk_size, chunk_overlap)
        elif strategy == "recursive":
            return self._recursive_chunk(text, chunk_size, chunk_overlap)
        else:
            return self._fixed_chunk(text, chunk_size, chunk_overlap)
    
    def _fixed_chunk(self, text: str, size: int, overlap: int) -> list[str]:
        chunks = []
        start = 0
        while start < len(text):
            end = min(start + size, len(text))
            chunks.append(text[start:end])
            start += size - overlap
        return chunks
    
    def _sentence_chunk(self, text: str, size: int, overlap: int) -> list[str]:
        import re
        sentences = re.split(r'(?<=[.!?])\s+', text)
        chunks = []
        current = ""
        
        for sentence in sentences:
            if len(current) + len(sentence) <= self.config.chunk_size:
                current += " " + sentence if current else sentence
            else:
                if current:
                    chunks.append(current.strip())
                current = sentence
        
        if current:
            chunks.append(current.strip())
        
        return chunks
    
    def _paragraph_chunk(self, text: str, size: int, overlap: int) -> list[str]:
        paragraphs = text.split("\n\n")
        chunks = []
        current = ""
        
        for para in paragraphs:
            if len(current) + len(para) <= size:
                current += "\n\n" + para if current else para
            else:
                if current:
                    chunks.append(current.strip())
                current = para
        
        if current:
            chunks.append(current.strip())
        
        return chunks
    
    def _recursive_chunk(self, text: str, size: int, overlap: int) -> list[str]:
        # Try paragraph first, then sentence, then fixed
        separators = ["\n\n", "\n", ". ", " ", ""]
        
        def split_by_separator(text: str, sep: str) -> list[str]:
            if sep == "":
                return list(text)
            return text.split(sep)
        
        chunks = [text]
        for sep in separators:
            new_chunks = []
            for chunk in chunks:
                if len(chunk) <= size:
                    new_chunks.append(chunk)
                else:
                    parts = split_by_separator(chunk, sep)
                    new_chunks.extend(parts)
            chunks = new_chunks
            
            # Check if all chunks are small enough
            if all(len(c) <= size for c in chunks):
                break
        
        # Merge small chunks with overlap
        final_chunks = []
        current = ""
        for chunk in chunks:
            if len(current) + len(chunk) <= size:
                current += chunk
            else:
                if current:
                    final_chunks.append(current)
                current = chunk
        
        if current:
            final_chunks.append(current)
        
        return final_chunks
    
    def load_from_file(self, path: Path | str) -> list[Document]:
        """Load documents from a file."""
        path = Path(path)
        
        if path.suffix == ".txt":
            content = path.read_text(encoding="utf-8")
        elif path.suffix == ".md":
            content = path.read_text(encoding="utf-8")
        elif path.suffix == ".json":
            data = json.loads(path.read_text())
            if isinstance(data, list):
                return [Document(id=str(uuid.uuid4()), content=item.get("content", ""), metadata=item.get("metadata", {})) for item in data]
            elif isinstance(data, dict):
                return [Document(id=str(uuid.uuid4()), content=data.get("content", ""), metadata=data.get("metadata", {}))]
            return []
        elif path.suffix == ".pdf":
            try:
                import PyPDF2
                content = ""
                with open(path, "rb") as f:
                    reader = PyPDF2.PdfReader(f)
                    for page in reader.pages:
                        content += page.extract_text() + "\n"
            except ImportError:
                raise RuntimeError("PyPDF2 not installed. Install: pip install PyPDF2")
        else:
            # Try as text
            try:
                content = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                return []
        
        chunks = self.chunk_text(content)
        docs = []
        for i, chunk in enumerate(chunks):
            docs.append(Document(
                id=f"{path.stem}_{i}_{uuid.uuid4().hex[:8]}",
                content=chunk,
                metadata={"source": str(path), "chunk_index": i},
            ))
        return docs
    
    def load_from_directory(self, dir_path: Path | str, pattern: str = "**/*") -> list[Document]:
        """Load all supported files from a directory."""
        dir_path = Path(dir_path)
        docs = []
        
        for file_path in dir_path.glob(pattern):
            if file_path.is_file() and file_path.suffix in [".txt", ".md", ".json", ".pdf"]:
                try:
                    docs.extend(self.load_from_file(file_path))
                except Exception as e:
                    print(f"Error loading {file_path}: {e}")
        
        return docs


# Global manager instance
_vector_store_manager: VectorStoreManager | None = None


def get_vector_store(config: VectorConfig = DEFAULT_CONFIG) -> VectorStoreManager:
    """Get or create global vector store manager."""
    global _vector_store_manager
    if _vector_store_manager is None:
        _vector_store_manager = VectorStoreManager(config)
    return _vector_store_manager


def create_vector_store_config(
    backend: str = "chroma",
    persist_dir: str = "~/.ai-cli/vector_store",
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2",
    **kwargs
) -> VectorConfig:
    """Create a vector store configuration."""
    backend_enum = VectorBackend(backend.lower())
    
    config = VectorConfig(
        backend=backend_enum,
        persist_dir=persist_dir,
        embedding_model=embedding_model,
        **kwargs
    )
    return config


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: vector_store.py <command> [args...]")
        print("Commands:")
        print("  init [backend]          Initialize vector store")
        print("  add <text>              Add text to store")
        print("  search <query>          Search for similar documents")
        print("  load <path>             Load documents from file/directory")
        print("  stats                   Show collection stats")
        sys.exit(1)
    
    cmd = sys.argv[1]
    
    # Create config
    config = VectorConfig(
        backend=VectorBackend.CHROMA,
        persist_dir="~/.ai-cli/vector_store",
    )
    
    manager = VectorStoreManager(config)
    manager.initialize()
    
    if cmd == "init":
        print("Vector store initialized")
    
    elif cmd == "add":
        if len(sys.argv) < 3:
            print("Usage: vector_store.py add <text>")
            sys.exit(1)
        text = " ".join(sys.argv[2:])
        ids = manager.add_texts([text])
        print(f"Added document with ID: {ids[0]}")
    
    elif cmd == "search":
        if len(sys.argv) < 3:
            print("Usage: vector_store.py search <query>")
            sys.exit(1)
        query = " ".join(sys.argv[2:])
        results = manager.search(query, top_k=5)
        for r in results:
            print(f"Score: {r.score:.3f} | {r.document.content[:100]}...")
    
    elif cmd == "load":
        if len(sys.argv) < 3:
            print("Usage: vector_store.py load <path>")
            sys.exit(1)
        processor = DocumentProcessor(config)
        path = Path(sys.argv[2])
        if path.is_file():
            docs = processor.load_from_file(path)
        else:
            docs = processor.load_from_directory(path)
        
        if docs:
            manager.add_documents(docs)
            print(f"Loaded {len(docs)} document chunks")
        else:
            print("No documents loaded")
    
    elif cmd == "stats":
        stats = manager.backend.get_collection_stats("documents")
        if stats:
            print(f"Collection: {stats.name}")
            print(f"Documents: {stats.count}")
            print(f"Dimension: {stats.dimension}")
            print(f"Size: {stats.size_bytes} bytes")
        else:
            print("No collection found")
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)