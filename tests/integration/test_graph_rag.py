"""Integration tests for graph_rag module."""

def test_graph_rag_module_smoke():
    """Smoke test for graph_rag module."""
    import graph_rag
    assert hasattr(graph_rag, 'KnowledgeGraph')


def test_knowledge_graph_smoke():
    """Smoke test for KnowledgeGraph."""
    from graph_rag import KnowledgeGraph
    kg = KnowledgeGraph()
    assert kg is not None


def test_graph_rag_class_smoke():
    """Smoke test for GraphRAG."""
    from graph_rag import GraphRAG, KnowledgeGraph
    kg = KnowledgeGraph()
    rag = GraphRAG(kg)
    assert rag is not None