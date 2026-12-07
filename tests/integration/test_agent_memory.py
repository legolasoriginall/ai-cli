"""Integration tests for agent_memory module."""

def test_agent_memory_smoke():
    """Smoke test for agent_memory module."""
    import agent_memory
    assert hasattr(agent_memory, 'MemoryManager')


def test_memory_manager_smoke():
    """Smoke test for MemoryManager."""
    from agent_memory import MemoryManager
    manager = MemoryManager(agent_id="test_agent")
    assert manager is not None