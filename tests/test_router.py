"""Tests for router module."""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

# Import the router module
import router


class TestRouter:
    def test_record_and_usage_stats(self) -> None:
        # Use a temp file for testing
        with tempfile.TemporaryDirectory() as tmpdir:
            test_file = Path(tmpdir) / "usage.json"
            with patch.object(router, 'USAGE_FILE', test_file):
                # Test record
                router._record("local", True)
                router._record("local", False)
                router._record("opencode", True)
                
                stats = router.usage_stats()
                assert stats["local"]["ok"] == 1
                assert stats["local"]["fail"] == 1
                assert stats["local"]["calls"] == 2
                assert stats["opencode"]["ok"] == 1
                assert stats["opencode"]["fail"] == 0
                assert stats["opencode"]["calls"] == 1

    def test_auto_order_default(self) -> None:
        # When free_ai discovery fails, returns default
        mock_free_ai = MagicMock()
        mock_free_ai.discover_order.side_effect = ImportError("no module")
        with patch.dict(sys.modules, {'free_ai': mock_free_ai}):
            order = router._auto_order(router.DEFAULT_ORDER)
            assert order == router.DEFAULT_ORDER

    def test_auto_order_offline(self) -> None:
        with patch.dict(os.environ, {"AI_OFFLINE": "1"}):
            order = router._auto_order(router.DEFAULT_ORDER)
            assert order == router.DEFAULT_ORDER

    def test_auto_order_with_discovery(self) -> None:
        # Mock free_ai to return discovered order
        mock_free_ai = MagicMock()
        mock_free_ai.discover_order.return_value = ["blockrun", "opencode"]
        with patch.dict(sys.modules, {'free_ai': mock_free_ai}):
            order = router._auto_order(router.DEFAULT_ORDER)
            assert order == ("local", "blockrun", "opencode")

    def test_route_result_structure(self) -> None:
        # Test that route returns correct structure
        with patch('router._generate_local', return_value="test answer"):
            result = router.route("test prompt", order=("local",))
            assert "answer" in result
            assert "provider" in result
            assert "tried" in result
            assert result["provider"] == "local"
            assert result["answer"] == "test answer"

    def test_route_empty_response(self) -> None:
        with patch('router._generate_local', return_value="   "):
            result = router.route("test prompt", order=("local",))
            assert result["answer"] == ""
            assert result["provider"] == ""
            assert "errors" in result


class TestRouterFileLocking:
    """Test that file locking prevents race conditions."""
    
    def test_concurrent_writes(self) -> None:
        """Simulate concurrent writes to usage.json."""
        with tempfile.TemporaryDirectory() as tmpdir:
            test_file = Path(tmpdir) / "usage.json"
            with patch.object(router, 'USAGE_FILE', test_file):
                import threading
                import time
                
                def write_stats(provider: str, count: int) -> None:
                    for _ in range(count):
                        router._record(provider, True)
                        time.sleep(0.001)
                
                threads = [
                    threading.Thread(target=write_stats, args=("local", 10)),
                    threading.Thread(target=write_stats, args=("opencode", 10)),
                ]
                
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
                
                stats = router.usage_stats()
                # Both should have 10 calls each
                assert stats["local"]["calls"] == 10
                assert stats["opencode"]["calls"] == 10
