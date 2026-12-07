"""Integration tests for multimodal module."""

def test_multimodal_smoke():
    """Smoke test for multimodal module."""
    import multimodal
    assert hasattr(multimodal, 'MediaManager')


def test_media_manager_smoke():
    """Smoke test for MediaManager."""
    from multimodal import MediaManager
    manager = MediaManager()
    assert manager is not None