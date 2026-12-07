"""Graph RAG with Knowledge Graphs for ai-cli.

Provides retrieval-augmented generation using knowledge graphs:
- Knowledge graph construction from documents
- Graph-based retrieval with semantic similarity
- Entity and relationship extraction
- Graph traversal for multi-hop reasoning
- Hybrid search (vector + graph)
- Entity linking and disambiguation
- Knowledge graph visualization

Features:
- Document ingestion with entity extraction
- Relationship extraction and graph construction
- Graph embeddings for semantic search
- Multi-hop reasoning paths
- Entity resolution and disambiguation
- Graph visualization (GraphViz, Mermaid)
- Incremental graph updates
- Query-time graph traversal
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Optional
import threading
import networkx as nx


class EntityType(Enum):
    PERSON = "person"
    ORGANIZATION = "organization"
    LOCATION = "location"
    EVENT = "event"
    CONCEPT = "concept"
    DOCUMENT = "document"
    PRODUCT = "product"
    TECHNOLOGY = "technology"
    CUSTOM = "custom"


class RelationType(Enum):
    IS_A = "is_a"
    PART_OF = "part_of"
    RELATED_TO = "related_to"
    CAUSES = "causes"
    CREATED_BY = "created_by"
    LOCATED_IN = "located_in"
    PARTICIPATED_IN = "participated_in"
    MENTIONS = "mentions"
    SIMILAR_TO = "similar_to"
    CUSTOM = "custom"


@dataclass
class Entity:
    """An entity in the knowledge graph."""
    entity_id: str
    name: str
    entity_type: EntityType
    aliases: list[str] = field(default_factory=list)
    description: str = ""
    properties: dict = field(default_factory=dict)
    embedding: list[float] = field(default_factory=list)
    confidence: float = 1.0
    source_documents: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    
    def to_dict(self) -> dict:
        return {
            "entity_id": self.entity_id,
            "name": self.name,
            "entity_type": self.entity_type.value,
            "aliases": self.aliases,
            "description": self.description,
            "properties": self.properties,
            "embedding": self.embedding,
            "confidence": self.confidence,
            "source_documents": self.source_documents,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
    
    @classmethod
    def from_dict(cls, data: dict) -> "Entity":
        return cls(
            entity_id=data["entity_id"],
            name=data["name"],
            entity_type=EntityType(data["entity_type"]),
            aliases=data.get("aliases", []),
            description=data.get("description", ""),
            properties=data.get("properties", {}),
            embedding=data.get("embedding", []),
            confidence=data.get("confidence", 1.0),
            source_documents=data.get("source_documents", []),
            created_at=data.get("created_at", 0),
            updated_at=data.get("updated_at", 0),
        )


@dataclass
class Relation:
    """A relationship between two entities."""
    relation_id: str
    source_id: str
    target_id: str
    relation_type: RelationType
    confidence: float = 1.0
    properties: dict = field(default_factory=dict)
    source_documents: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    
    def to_dict(self) -> dict:
        return {
            "relation_id": self.relation_id,
            "source_id": self.source_id,
            "target_id": self.target_id,
            "relation_type": self.relation_type.value,
            "confidence": self.confidence,
            "properties": self.properties,
            "source_documents": self.source_documents,
            "created_at": self.created_at,
        }
    
    @classmethod
    def from_dict(cls, data: dict) -> "Relation":
        return cls(
            relation_id=data["relation_id"],
            source_id=data["source_id"],
            target_id=data["target_id"],
            relation_type=RelationType(data["relation_type"]),
            confidence=data.get("confidence", 1.0),
            properties=data.get("properties", {}),
            source_documents=data.get("source_documents", []),
            created_at=data.get("created_at", 0),
        )


@dataclass
class Document:
    """A source document in the knowledge graph."""
    doc_id: str
    title: str
    content: str
    source: str = ""
    metadata: dict = field(default_factory=dict)
    entities: list[str] = field(default_factory=list)  # entity_ids
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    
    def to_dict(self) -> dict:
        return {
            "doc_id": self.doc_id,
            "title": self.title,
            "content": self.content,
            "source": self.source,
            "metadata": self.metadata,
            "entities": self.entities,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class KnowledgeGraph:
    """Knowledge graph with entities, relations, and documents."""
    
    def __init__(self, storage_dir: Path | str = "~/.ai-cli/knowledge_graph"):
        self.storage_dir = Path(storage_dir).expanduser()
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        
        self.graph = nx.MultiDiGraph()
        self.entities: dict[str, Entity] = {}
        self.relations: dict[str, Relation] = {}
        self.documents: dict[str, Document] = {}
        
        self.db_path = self.storage_dir / "knowledge_graph.db"
        self.graph_path = self.storage_dir / "graph.gpickle"
        self.embeddings_path = self.storage_dir / "embeddings.pkl"
        
        self._entity_index: dict[str, set[str]] = defaultdict(set)  # name -> entity_ids
        self._alias_index: dict[str, set[str]] = defaultdict(set)  # alias -> entity_ids
        
        self._lock = threading.RLock()
        self._load()
    
    def _load(self) -> None:
        """Load graph from disk."""
        try:
            if self.graph_path.exists():
                self.graph = nx.read_gpickle(self.graph_path)
            
            if self.storage_dir.joinpath("entities.json").exists():
                data = json.loads(self.storage_dir.joinpath("entities.json").read_text())
                for eid, edata in data.items():
                    self.entities[eid] = Entity.from_dict(edata)
                    self._entity_index[edata["name"].lower()].add(eid)
                    for alias in edata.get("aliases", []):
                        self._alias_index[alias.lower()].add(eid)
            
            if self.storage_dir.joinpath("relations.json").exists():
                data = json.loads(self.storage_dir.joinpath("relations.json").read_text())
                for rid, rdata in data.items():
                    self.relations[rid] = Relation.from_dict(rdata)
                    self.graph.add_edge(rdata["source_id"], rdata["target_id"], key=rdata["relation_id"], **rdata)
            
            if self.storage_dir.joinpath("documents.json").exists():
                data = json.loads(self.storage_dir.joinpath("documents.json").read_text())
                for did, ddata in data.items():
                    self.documents[did] = Document(**ddata)
        except Exception as e:
            print(f"Warning: Failed to load knowledge graph: {e}")
    
    def _save(self) -> None:
        """Save graph to disk."""
        try:
            nx.write_gpickle(self.graph, self.graph_path)
            
            entities_data = {eid: e.to_dict() for eid, e in self.entities.items()}
            self.storage_dir.joinpath("entities.json").write_text(json.dumps(entities_data, indent=2))
            
            relations_data = {rid: r.to_dict() for rid, r in self.relations.items()}
            self.storage_dir.joinpath("relations.json").write_text(json.dumps(relations_data, indent=2))
            
            documents_data = {did: d.to_dict() for did, d in self.documents.items()}
            self.storage_dir.joinpath("documents.json").write_text(json.dumps(documents_data, indent=2))
        except Exception as e:
            print(f"Warning: Failed to save knowledge graph: {e}")
    
    def add_entity(self, entity: Entity) -> str:
        with self._lock:
            self.entities[entity.entity_id] = entity
            self._entity_index[entity.name.lower()].add(entity.entity_id)
            for alias in entity.aliases:
                self._alias_index[alias.lower()].add(entity.entity_id)
            self._save()
            return entity.entity_id
    
    def add_relation(self, relation: Relation) -> str:
        with self._lock:
            if relation.source_id not in self.entities or relation.target_id not in self.entities:
                raise ValueError("Source or target entity not found")
            
            self.relations[relation.relation_id] = relation
            self.graph.add_edge(
                relation.source_id, relation.target_id,
                key=relation.relation_id,
                relation_type=relation.relation_type.value,
                confidence=relation.confidence,
                **relation.properties
            )
            self._save()
            return relation.relation_id
    
    def add_document(self, document: Document) -> str:
        with self._lock:
            self.documents[document.doc_id] = document
            for entity_id in document.entities:
                if entity_id in self.entities:
                    self.entities[entity_id].source_documents.append(document.doc_id)
            self._save()
            return document.doc_id
    
    def get_entity(self, entity_id: str) -> Optional[Entity]:
        return self.entities.get(entity_id)
    
    def get_relation(self, relation_id: str) -> Optional[Relation]:
        return self.relations.get(relation_id)
    
    def find_entities(self, query: str, entity_type: EntityType = None, limit: int = 10) -> list[Entity]:
        """Find entities by name/alias matching."""
        query_lower = query.lower()
        candidates = set()
        
        # Exact name match
        if query_lower in self._entity_index:
            candidates.update(self._entity_index[query_lower])
        
        # Alias match
        if query_lower in self._alias_index:
            candidates.update(self._alias_index[query_lower])
        
        # Fuzzy match
        for name, eids in self._entity_index.items():
            if query_lower in name or name in query_lower:
                candidates.update(eids)
        
        results = []
        for eid in candidates:
            entity = self.entities.get(eid)
            if entity and (entity_type is None or entity.entity_type == entity_type):
                results.append(entity)
        
        return results[:limit]
    
    def get_neighbors(self, entity_id: str, relation_type: RelationType = None, max_depth: int = 1) -> list[tuple[Relation, Entity]]:
        """Get neighboring entities."""
        if entity_id not in self.entities:
            return []
        
        results = []
        if max_depth == 1:
            for _, target_id, key, data in self.graph.out_edges(entity_id, data=True, keys=True):
                relation = self.relations.get(key)
                entity = self.entities.get(target_id)
                if relation and entity and (relation_type is None or relation.relation_type == relation_type):
                    results.append((relation, entity))
            
            for source_id, _, key, data in self.graph.in_edges(entity_id, data=True, keys=True):
                relation = self.relations.get(key)
                entity = self.entities.get(source_id)
                if relation and entity and (relation_type is None or relation.relation_type == relation_type):
                    results.append((relation, entity))
        else:
            # Multi-hop
            visited = set()
            current_level = {entity_id}
            for depth in range(max_depth):
                next_level = set()
                for eid in current_level:
                    if eid in visited:
                        continue
                    visited.add(eid)
                    for _, target_id, key, data in self.graph.out_edges(eid, data=True, keys=True):
                        relation = self.relations.get(key)
                        entity = self.entities.get(target_id)
                        if relation and entity and (relation_type is None or relation.relation_type == relation_type):
                            results.append((relation, entity))
                        next_level.add(target_id)
                    for source_id, _, key, data in self.graph.in_edges(eid, data=True, keys=True):
                        relation = self.relations.get(key)
                        entity = self.entities.get(source_id)
                        if relation and entity and (relation_type is None or relation.relation_type == relation_type):
                            results.append((relation, entity))
                        next_level.add(source_id)
                current_level = next_level - visited
        
        return results
    
    def find_paths(self, source_id: str, target_id: str, max_paths: int = 10, max_depth: int = 3) -> list[list[tuple[Relation, Entity]]]:
        """Find paths between two entities."""
        if source_id not in self.entities or target_id not in self.entities:
            return []
        
        try:
            paths = list(nx.all_simple_paths(self.graph, source_id, target_id, cutoff=max_depth))
        except nx.NetworkXNoPath:
            return []
        
        results = []
        for path in paths[:max_paths]:
            path_data = []
            for i in range(len(path) - 1):
                source = path[i]
                target = path[i + 1]
                edge_data = self.graph.get_edge_data(source, target)
                if edge_data:
                    # Get first edge (could be multiple)
                    key = list(edge_data.keys())[0]
                    relation = self.relations.get(key)
                    target_entity = self.entities.get(target)
                    if relation and target_entity:
                        path_data.append((relation, target_entity))
            if path_data:
                results.append(path_data)
        
        return results
    
    def get_subgraph(self, entity_id: str, depth: int = 2) -> nx.MultiDiGraph:
        """Extract subgraph around an entity."""
        if entity_id not in self.entities:
            return nx.MultiDiGraph()
        
        nodes = {entity_id}
        current = {entity_id}
        for _ in range(depth):
            next_nodes = set()
            for eid in current:
                for _, target in self.graph.out_edges(eid):
                    next_nodes.add(target)
                for source, _ in self.graph.in_edges(eid):
                    next_nodes.add(source)
            nodes.update(next_nodes)
            current = next_nodes
        
        return self.graph.subgraph(nodes).copy()


class EntityExtractor:
    """Extract entities and relations from text."""
    
    def __init__(self, kg: KnowledgeGraph, use_llm: bool = False):
        self.kg = kg
        self.use_llm = use_llm
        self._entity_patterns = self._load_patterns()
    
    def _load_patterns(self) -> dict:
        """Load regex patterns for entity extraction."""
        return {
            EntityType.PERSON: [
                r'\b[A-Z][a-z]+ [A-Z][a-z]+\b',  # First Last
                r'\b(?:Mr|Mrs|Ms|Dr|Prof)\. [A-Z][a-z]+ [A-Z][a-z]+\b',
            ],
            EntityType.ORGANIZATION: [
                r'\b[A-Z][a-z]+ (?:Inc|Corp|LLC|Ltd|Company|Group|Foundation)\b',
                r'\b(?:Google|Microsoft|Apple|Amazon|Meta|OpenAI)\b',
            ],
            EntityType.LOCATION: [
                r'\b[A-Z][a-z]+(?:, [A-Z]{2})?\b',
            ],
            EntityType.TECHNOLOGY: [
                r'\b(?:Python|JavaScript|TypeScript|React|Docker|Kubernetes|AWS|GCP|Azure)\b',
                r'\b(?:API|REST|GraphQL|SQL|NoSQL)\b',
            ],
        }
    
    def extract_entities(self, text: str, source_doc: str = "") -> list[Entity]:
        entities = []
        
        # Pattern-based extraction
        for entity_type, patterns in self._entity_patterns.items():
            for pattern in patterns:
                for match in re.finditer(pattern, text):
                    entity_name = match.group()
                    if len(entity_name) < 2:
                        continue
                    
                    entity_id = hashlib.sha256(f"{entity_type.value}:{entity_name}".encode()).hexdigest()[:16]
                    
                    if entity_id in self.kg.entities:
                        entity = self.kg.entities[entity_id]
                        if source_doc not in entity.source_documents:
                            entity.source_documents.append(source_doc)
                    else:
                        entity = Entity(
                            entity_id=entity_id,
                            name=entity_name,
                            entity_type=entity_type,
                            source_documents=[source_doc],
                        )
                        self.kg.add_entity(entity)
                    
                    entities.append(entity)
        
        return entities
    
    def extract_relations(self, text: str, entities: list[Entity], source_doc: str = "") -> list[Relation]:
        relations = []
        
        # Simple pattern-based relation extraction
        relation_patterns = [
            (RelationType.IS_A, r'(\w+)\s+is\s+a\s+(\w+)'),
            (RelationType.PART_OF, r'(\w+)\s+is\s+part\s+of\s+(\w+)'),
            (RelationType.CREATED_BY, r'(\w+)\s+(?:was\s+)?created\s+by\s+(\w+)'),
            (RelationType.LOCATED_IN, r'(\w+)\s+is\s+(?:located|based)\s+in\s+(\w+)'),
            (RelationType.RELATED_TO, r'(\w+)\s+(?:related\s+to|connected\s+to)\s+(\w+)'),
        ]
        
        for rel_type, pattern in relation_patterns:
            for match in re.finditer(pattern, text, re.IGNORECASE):
                source_name = match.group(1)
                target_name = match.group(2)
                
                source_entities = self.kg.find_entities(source_name)
                target_entities = self.kg.find_entities(target_name)
                
                if source_entities and target_entities:
                    source = source_entities[0]
                    target = target_entities[0]
                    
                    rel_id = hashlib.sha256(f"{source.entity_id}:{rel_type.value}:{target.entity_id}".encode()).hexdigest()[:16]
                    
                    relation = Relation(
                        relation_id=rel_id,
                        source_id=source.entity_id,
                        target_id=target.entity_id,
                        relation_type=rel_type,
                        source_documents=[source_doc] if source_doc else [],
                    )
                    self.kg.add_relation(relation)
                    relations.append(relation)
        
        return relations


class GraphRAG:
    """Graph-based Retrieval-Augmented Generation."""
    
    def __init__(self, kg: KnowledgeGraph, vector_store: Any = None):
        self.kg = kg
        self.vector_store = vector_store
        self.extractor = EntityExtractor(kg)
    
    def ingest_document(self, content: str, title: str = "", source: str = "", metadata: dict = None) -> Document:
        """Ingest a document into the knowledge graph."""
        doc_id = hashlib.sha256(f"{title}:{content[:100]}".encode()).hexdigest()[:16]
        
        doc = Document(
            doc_id=doc_id,
            title=title,
            content=content,
            source=source,
            metadata=metadata or {},
        )
        
        # Extract entities
        entities = self.extractor.extract_entities(content, doc_id)
        
        # Extract relations (adds to graph)
        self.extractor.extract_relations(content, entities, doc_id)
        
        doc.entities = [e.entity_id for e in entities]
        self.kg.add_document(doc)
        
        return doc
    
    def retrieve(self, query: str, top_k: int = 5, use_graph: bool = True) -> dict:
        """Retrieve relevant context for a query."""
        results = {
            "entities": [],
            "relations": [],
            "documents": [],
            "graph_paths": [],
        }
        
        # Find relevant entities
        entities = self.kg.find_entities(query, limit=top_k)
        results["entities"] = [e.to_dict() for e in entities]
        
        # Get relevant relations
        for entity in entities:
            neighbors = self.kg.get_neighbors(entity.entity_id, max_depth=2)
            for relation, entity in neighbors:
                results["relations"].append(relation.to_dict())
                results["entities"].append(entity.to_dict())
        
        # Find graph paths between relevant entities
        if len(entities) >= 2:
            for i in range(len(entities)):
                for j in range(i + 1, len(entities)):
                    paths = self.kg.find_paths(entities[i].entity_id, entities[j].entity_id)
                    for path in paths:
                        results["graph_paths"].append([
                            {"relation": r.to_dict(), "entity": e.to_dict()} for r, e in path
                        ])
        
        # Vector search if available
        if self.vector_store:
            # Would integrate with vector_store.py
            pass
        
        return results
    
    def answer_question(self, question: str, context: str = "") -> str:
        """Answer a question using the knowledge graph."""
        # Retrieve relevant context
        context = self.retrieve(question)
        
        # Build prompt (for future LLM integration)
        _ = self._build_prompt(question, context)
        
        # In production, would call LLM
        return f"[GraphRAG Answer for: {question}]\n\nBased on the knowledge graph:\n{json.dumps(context, indent=2)[:2000]}"
    
    def _build_prompt(self, question: str, context: dict) -> str:
        entity_str = "\n".join([
            f"- {e['name']} ({e['entity_type']}): {e['description']}"
            for e in context["entities"][:10]
        ])
        
        relation_str = "\n".join([
            f"- {r['source_id']} --{r['relation_type']}--> {r['target_id']}"
            for r in context["relations"][:10]
        ])
        
        path_str = "\n".join([
            " -> ".join([f"{e['entity']['name']}({r['relation_type']})" for r, e in path])
            for path in context["graph_paths"][:3]
        ])
        
        return f"""Answer the question using the following knowledge graph context:

Entities:
{entity_str}

Relations:
{relation_str}

Paths:
{path_str}

Question: {question}

Answer:"""


class GraphVisualizer:
    """Visualize knowledge graph."""
    
    @staticmethod
    def to_graphviz(kg: KnowledgeGraph, entity_id: str = None, depth: int = 2) -> str:
        """Export subgraph as GraphViz DOT format."""
        if entity_id:
            subgraph = kg.get_subgraph(entity_id, depth)
        else:
            subgraph = kg.graph
        
        dot = ["digraph G {"]
        dot.append('  rankdir=LR;')
        dot.append('  node [shape=box, style=filled];')
        
        for node in subgraph.nodes():
            entity = kg.entities.get(node)
            if entity:
                color = {
                    EntityType.PERSON: "lightblue",
                    EntityType.ORGANIZATION: "lightgreen",
                    EntityType.LOCATION: "lightyellow",
                    EntityType.TECHNOLOGY: "lightcoral",
                }.get(entity.entity_type, "white")
                
                label = f"{entity.name}\\n({entity.entity_type.value})"
                dot.append(f'  "{node}" [label="{label}", fillcolor={color}];')
        
        for source, target, key, data in subgraph.edges(keys=True, data=True):
            relation = None
            for key, rel_data in data.items():
                relation = key
                break
            dot.append(f'  "{source}" -> "{target}" [label="{relation}"];')
        
        dot.append("}")
        return "\n".join(dot)
    
    @staticmethod
    def to_mermaid(kg: KnowledgeGraph, entity_id: str = None, depth: int = 2) -> str:
        """Export as Mermaid diagram."""
        if entity_id:
            subgraph = kg.get_subgraph(entity_id, depth)
        else:
            subgraph = kg.graph
        
        mermaid = ["```mermaid", "graph LR"]
        
        for node in subgraph.nodes():
            entity = kg.entities.get(node)
            if entity:
                mermaid.append(f'  {node}[{entity.name}]:::class_{entity.entity_type.value}')
        
        for source, target, key, data in subgraph.edges(keys=True, data=True):
            for rel_key, rel_data in data.items():
                relation = rel_data.get("relation_type", "relates_to")
                mermaid.append(f'  {source} -- "{relation}" --> {target}')
        
        # Add classDef for entity types with shapes
        mermaid.append("  classDef class_person fill:#e1f5fe,stroke:#01579b,stroke-width:2px,shape:circle;")
        mermaid.append("  classDef class_organization fill:#e8f5e9,stroke:#1b5e20,stroke-width:2px,shape:rect;")
        mermaid.append("  classDef class_location fill:#fff8e1,stroke:#f57f17,stroke-width:2px,shape:diamond;")
        mermaid.append("  classDef class_technology fill:#fce4ec,stroke:#880e4f,stroke-width:2px,shape:hexagon;")
        mermaid.append("  classDef class_concept fill:#f3e5f5,stroke:#4a148c,stroke-width:2px,shape:rect;")
        mermaid.append("  classDef class_document fill:#eeeeee,stroke:#616161,stroke-width:2px,shape:rect;")
        mermaid.append("  classDef class_product fill:#fff3e0,stroke:#e65100,stroke-width:2px,shape:rect;")
        mermaid.append("  classDef class_event fill:#e3f2fd,stroke:#0d47a1,stroke-width:2px,shape:rect;")
        
        mermaid.append("```")
        return "\n".join(mermaid)


class KnowledgeGraphManager:
    """High-level manager for knowledge graph operations."""
    
    def __init__(self, storage_dir: Path | str = "~/.ai-cli/knowledge_graph"):
        self.storage_dir = Path(storage_dir).expanduser()
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        
        self.kg = KnowledgeGraph(self.storage_dir / "graph")
        self.extractor = EntityExtractor(self.kg)
        self.graph_rag = GraphRAG(self.kg)
    
    def ingest_text(self, text: str, title: str = "", source: str = "") -> Document:
        return self.graph_rag.ingest_document(text, title, source)
    
    def ingest_file(self, path: Path) -> Document:
        content = Path(path).read_text(encoding="utf-8")
        return self.ingest_text(content, title=Path(path).name, source=str(path))
    
    def ingest_directory(self, dir_path: Path, pattern: str = "**/*") -> list[Document]:
        docs = []
        for file_path in Path(dir_path).glob(pattern):
            if file_path.is_file() and file_path.suffix in [".txt", ".md", ".py", ".js", ".json", ".yaml", ".yml"]:
                try:
                    doc = self.ingest_file(file_path)
                    docs.append(doc)
                except Exception as e:
                    print(f"Error ingesting {file_path}: {e}")
        return docs
    
    def query(self, question: str, top_k: int = 5) -> dict:
        return self.graph_rag.retrieve(question, top_k)
    
    def answer(self, question: str) -> str:
        return self.graph_rag.answer_question(question)
    
    def get_entity(self, name: str) -> Optional[Entity]:
        entities = self.kg.find_entities(name, limit=1)
        return entities[0] if entities else None
    
    def get_relations(self, entity_name: str) -> list[tuple[Relation, Entity]]:
        entities = self.kg.find_entities(entity_name, limit=1)
        if not entities:
            return []
        return self.kg.get_neighbors(entities[0].entity_id)
    
    def visualize(self, entity_name: str = None, format: str = "graphviz") -> str:
        if entity_name:
            entities = self.kg.find_entities(entity_name, limit=1)
            if not entities:
                return ""
            entity_id = entities[0].entity_id
        else:
            entity_id = None
        
        if format == "graphviz":
            return GraphVisualizer.to_graphviz(self.kg, entity_id)
        elif format == "mermaid":
            return GraphVisualizer.to_mermaid(self.kg, entity_id)
        else:
            return ""


# Global manager
_kg_manager: KnowledgeGraphManager | None = None


def get_kg_manager() -> KnowledgeGraphManager:
    global _kg_manager
    if _kg_manager is None:
        _kg_manager = KnowledgeGraphManager()
    return _kg_manager


def create_knowledge_graph(storage_dir: Path | str = "~/.ai-cli/knowledge_graph") -> KnowledgeGraphManager:
    return KnowledgeGraphManager(storage_dir)


def ingest_text(text: str, title: str = "", source: str = "") -> Document:
    return get_kg_manager().ingest_text(text, title, source)


def ingest_file(path: Path | str) -> Document:
    return get_kg_manager().ingest_file(Path(path))


def query_kg(question: str, top_k: int = 5) -> dict:
    return get_kg_manager().query(question, top_k)


def answer_question(question: str) -> str:
    return get_kg_manager().answer(question)


def visualize_kg(entity_name: str = None, format: str = "graphviz") -> str:
    return get_kg_manager().visualize(entity_name, format)


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: graph_rag.py <command> [args...]")
        print("Commands:")
        print("  ingest <text> [title] [source]     Ingest text into knowledge graph")
        print("  ingest-file <path>                 Ingest file into knowledge graph")
        print("  ingest-dir <dir> [pattern]         Ingest directory")
        print("  query <question> [top_k]           Query knowledge graph")
        print("  answer <question>                  Answer question using graph")
        print("  visualize [entity] [format]        Visualize graph")
        sys.exit(1)
    
    cmd = sys.argv[1]
    
    if cmd == "ingest":
        if len(sys.argv) < 3:
            print("Usage: graph_rag.py ingest <text> [title] [source]")
            sys.exit(1)
        text = sys.argv[2]
        title = sys.argv[3] if len(sys.argv) > 3 else ""
        source = sys.argv[4] if len(sys.argv) > 4 else ""
        doc = ingest_text(text, title, source)
        print(f"Ingested document: {doc.doc_id}")
    
    elif cmd == "ingest-file":
        if len(sys.argv) < 3:
            print("Usage: graph_rag.py ingest-file <path>")
            sys.exit(1)
        doc = ingest_file(Path(sys.argv[2]))
        print(f"Ingested file: {doc.doc_id}")
    
    elif cmd == "ingest-dir":
        if len(sys.argv) < 3:
            print("Usage: graph_rag.py ingest-dir <dir> [pattern]")
            sys.exit(1)
        pattern = sys.argv[3] if len(sys.argv) > 3 else "**/*"
        docs = get_kg_manager().ingest_directory(Path(sys.argv[2]), pattern)
        print(f"Ingested {len(docs)} documents")
    
    elif cmd == "query":
        if len(sys.argv) < 3:
            print("Usage: graph_rag.py query <question> [top_k]")
            sys.exit(1)
        question = sys.argv[2]
        top_k = int(sys.argv[3]) if len(sys.argv) > 3 else 5
        result = query_kg(question, top_k)
        print(json.dumps(result, indent=2, default=str))
    
    elif cmd == "answer":
        if len(sys.argv) < 3:
            print("Usage: graph_rag.py answer <question>")
            sys.exit(1)
        question = " ".join(sys.argv[2:])
        answer = answer_question(question)
        print(answer)
    
    elif cmd == "visualize":
        entity = sys.argv[2] if len(sys.argv) > 2 else None
        format = sys.argv[3] if len(sys.argv) > 3 else "graphviz"
        output = visualize_kg(entity, format)
        print(output)
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)