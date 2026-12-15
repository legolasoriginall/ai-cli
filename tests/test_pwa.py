"""Tests for distributed_ai.pwa (manifest/service worker/offline/assets/HTTP routes)."""

import asyncio
import importlib.util
import json
from collections.abc import Coroutine
from pathlib import Path
from typing import Any, TypeVar

import pytest

from distributed_ai.pwa import (
    PWAConfig,
    PWAManager,
    PWAServer,
    generate_all_icons,
    generate_icon_svg,
    generate_pwa_html,
)

HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None

_T = TypeVar("_T")


def _run(coro: Coroutine[Any, Any, _T]) -> _T:
    return asyncio.run(coro)


class TestPWAManager:
    def test_manifest_is_valid_json_with_config(self, tmp_path: Path) -> None:
        manager = PWAManager(PWAConfig(name="My App", short_name="MyApp"), str(tmp_path))
        manifest = json.loads(manager.generate_manifest())
        assert manifest["name"] == "My App"
        assert manifest["short_name"] == "MyApp"
        assert manifest["display"] == "standalone"
        assert manifest["prefer_related_applications"] is False
        assert manifest["icons"]
        assert manifest["shortcuts"]

    def test_service_worker_mentions_caches(self, tmp_path: Path) -> None:
        manager = PWAManager(static_dir=str(tmp_path))
        sw = manager.generate_service_worker()
        assert "serviceWorker" not in sw  # registration lives in the HTML page
        assert "CACHE_NAME" in sw
        assert "STATIC_ASSETS" in sw
        assert "/manifest.json" in sw

    def test_offline_page(self, tmp_path: Path) -> None:
        manager = PWAManager(static_dir=str(tmp_path))
        page = manager.generate_offline_page()
        assert "Offline" in page
        assert "You're Offline" in page

    def test_icons_svg_size_and_colors(self, tmp_path: Path) -> None:
        manager = PWAManager(static_dir=str(tmp_path))
        svg = manager.generate_icons_svg(192)
        assert 'width="192"' in svg
        assert 'height="192"' in svg
        assert "#58a6ff" in svg
        assert "#a371f7" in svg

    def test_static_dir_created(self, tmp_path: Path) -> None:
        target = tmp_path / "nested" / "assets"
        PWAManager(static_dir=str(target))
        assert target.is_dir()


class TestHelpers:
    def test_generate_icon_svg_custom_colors(self) -> None:
        svg = generate_icon_svg(512, primary_color="#111111", secondary_color="#222222")
        assert 'width="512"' in svg
        assert "#111111" in svg
        assert "#222222" in svg

    def test_generate_pwa_html_contains_meta_and_sw_registration(self) -> None:
        html = generate_pwa_html(PWAConfig(name="DistAI App", theme_color="#abcdef"))
        assert '<link rel="manifest" href="/manifest.json">' in html
        assert 'content="#abcdef"' in html
        assert "serviceWorker.register('/sw.js')" in html
        assert "<title>DistAI App</title>" in html

    def test_generate_all_icons_writes_files(self, tmp_path: Path) -> None:
        icons_dir = tmp_path / "icons"
        generate_all_icons(str(icons_dir))
        for size in (72, 192, 512):
            assert (icons_dir / f"icon-{size}.svg").is_file()
        manifest = tmp_path / "manifest.json"
        assert manifest.is_file()
        json.loads(manifest.read_text())


class TestLazyAiohttp:
    def test_pwa_server_requires_aiohttp_when_missing(self, tmp_path: Path) -> None:
        import distributed_ai.pwa as pwa

        if HAS_AIOHTTP:
            pytest.skip("aiohttp is installed in this environment")
        server = PWAServer(PWAManager(static_dir=str(tmp_path)))
        with pytest.raises(ImportError, match="aiohttp"):
            server.setup_routes(getattr(pwa, "web").Application())


@pytest.mark.skipif(not HAS_AIOHTTP, reason="requires aiohttp (pip install -e .[distributed])")
class TestPWAServerHttp:
    def test_manifest_sw_offline_and_icon(self, tmp_path: Path) -> None:
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer

        manager = PWAManager(static_dir=str(tmp_path))
        app = web.Application()
        PWAServer(manager).setup_routes(app)

        async def scenario() -> None:
            client = TestClient(TestServer(app))
            await client.start_server()
            try:
                resp = await client.get("/manifest.json")
                assert resp.status == 200
                assert resp.content_type == "application/manifest+json"
                body = await resp.json()
                assert body["name"] == "Distributed AI"

                resp = await client.get("/sw.js")
                assert resp.status == 200
                assert "CACHE_NAME" in await resp.text()

                resp = await client.get("/offline.html")
                assert resp.status == 200
                assert "You're Offline" in await resp.text()

                resp = await client.get("/icons/icon-192.png")
                assert resp.status == 200
                assert resp.content_type == "image/svg+xml"
            finally:
                await client.close()

        _run(scenario())

    def test_push_endpoints(self, tmp_path: Path) -> None:
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer

        manager = PWAManager(static_dir=str(tmp_path))
        app = web.Application()
        PWAServer(manager).setup_routes(app)

        async def scenario() -> None:
            client = TestClient(TestServer(app))
            await client.start_server()
            try:
                resp = await client.post("/api/push/subscribe", json={"endpoint": "x"})
                assert resp.status == 200
                assert (await resp.json())["success"] is True

                resp = await client.post("/api/push/unsubscribe", json={"endpoint": "x"})
                assert resp.status == 200

                resp = await client.post("/api/push/send", json={"user_ids": ["u1", "u2"]})
                assert resp.status == 200
                assert (await resp.json())["sent"] == 2
            finally:
                await client.close()

        _run(scenario())
