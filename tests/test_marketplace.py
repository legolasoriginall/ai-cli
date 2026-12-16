"""Unit tests for distributed_ai.marketplace (no network, tmp storage)."""

import asyncio
import importlib.util
from pathlib import Path
from typing import Any

import pytest

try:
    pytest.importorskip("cryptography", reason="marketplace tests need cryptography (absent in CI lite env)")
except ImportError:
    pytest.skip("cryptography is present but unusable in this environment", allow_module_level=True)

from distributed_ai.incentives import Account, TokenEconomy
from distributed_ai.marketplace import (
    LicenseType,
    ModelCategory,
    ModelFormat,
    ModelMarketplace,
    ModelMetadata,
)


class FakeNetwork:
    """Minimal stand-in for P2PNetwork: records broadcasts, does no I/O."""

    def __init__(self) -> None:
        self.broadcasts: list[tuple[str, dict[str, Any]]] = []

    async def broadcast(self, msg_type: str, payload: dict[str, Any]) -> None:
        self.broadcasts.append((msg_type, payload))


def _metadata(**overrides: Any) -> ModelMetadata:
    fields: dict[str, Any] = {
        "model_id": "model-1",
        "name": "Tiny LLM",
        "description": "A tiny language model for tests",
        "version": "1.0.0",
        "author": "alice",
        "author_address": "aiAliceSeller",
        "category": ModelCategory.LLM,
        "format": ModelFormat.GGUF,
        "license": LicenseType.MIT,
        "tags": ["tiny", "llm"],
        "price_per_inference": 10,
        "free_tier_limit": 0,
    }
    fields.update(overrides)
    return ModelMetadata(**fields)


@pytest.fixture()
def economy() -> TokenEconomy:
    return TokenEconomy(initial_supply=100_000_000, stake_threshold=1000)


@pytest.fixture()
def network() -> FakeNetwork:
    return FakeNetwork()


def _ensure_account(economy: TokenEconomy, address: str) -> Account:
    """Insert a bare account for `address` (sellers need not derive from a key)."""
    account = economy.accounts.get(address)
    if account is None:
        account = Account(address=address, public_key=b"")
        economy.accounts[address] = account
    return account


@pytest.fixture()
def marketplace(tmp_path: Path, economy: TokenEconomy, network: FakeNetwork) -> ModelMarketplace:
    _ensure_account(economy, "aiAliceSeller")
    _ensure_account(economy, "aiBobSeller")
    return ModelMarketplace(economy, network, storage_dir=str(tmp_path / "market"))  # type: ignore[arg-type]


def _run(coro: Any) -> Any:
    """Run a coroutine to completion on a fresh event loop."""
    return asyncio.run(coro)


def _fund(economy: TokenEconomy, seed: bytes, amount: int = 5_000_000) -> str:
    """Create an account from `seed` and fund it from genesis; return its address."""
    address = economy.create_account(seed)
    economy.transfer("genesis", address, amount)
    return address


class TestPublishAndSearch:
    def test_publish_and_get_model(self, marketplace: ModelMarketplace, network: FakeNetwork) -> None:
        # Publish inside a running loop so the broadcast task is scheduled
        # (sync callers without a loop skip it gracefully — covered elsewhere).
        async def publish_and_drain() -> str:
            model_id = marketplace.publish_model(_metadata())
            await asyncio.sleep(0)
            return model_id

        model_id = _run(publish_and_drain())
        assert model_id == "model-1"
        model = marketplace.get_model("model-1")
        assert model is not None
        assert model.name == "Tiny LLM"
        assert marketplace.get_model("missing") is None
        assert any(kind == "marketplace_model_list" for kind, _ in network.broadcasts)

    def test_publish_rejects_duplicate_and_invalid(self, marketplace: ModelMarketplace) -> None:
        marketplace.publish_model(_metadata())
        with pytest.raises(ValueError, match="already exists"):
            marketplace.publish_model(_metadata())
        with pytest.raises(ValueError, match="required"):
            marketplace.publish_model(_metadata(model_id="model-2", name=""))

    def test_search_filters(self, marketplace: ModelMarketplace) -> None:
        marketplace.publish_model(_metadata())
        marketplace.publish_model(
            _metadata(
                model_id="model-2",
                name="Vision Net",
                description="Image classifier",
                author="bob",
                author_address="aiBobSeller",
                category=ModelCategory.VISION,
                format=ModelFormat.ONNX,
                tags=["vision"],
                price_per_inference=99,
            )
        )
        by_query = marketplace.search_models(query="tiny")
        assert [m.model_id for m in by_query] == ["model-1"]
        by_category = marketplace.search_models(category=ModelCategory.VISION)
        assert [m.model_id for m in by_category] == ["model-2"]
        by_author = marketplace.search_models(author="aiAliceSeller")
        assert [m.model_id for m in by_author] == ["model-1"]
        by_tag = marketplace.search_models(tags=["VISION"])
        assert [m.model_id for m in by_tag] == ["model-2"]
        by_price = marketplace.search_models(max_price=10)
        assert [m.model_id for m in by_price] == ["model-1"]
        assert marketplace.search_models(query="no-such-thing") == []

    def test_update_model_protects_identity_fields(self, marketplace: ModelMarketplace) -> None:
        marketplace.publish_model(_metadata())
        assert marketplace.update_model("model-1", {"name": "Renamed", "model_id": "hacked"}) is True
        model = marketplace.get_model("model-1")
        assert model is not None
        assert model.name == "Renamed"
        assert marketplace.update_model("missing", {"name": "x"}) is False

    def test_publish_with_file_copies_and_hashes(
        self, marketplace: ModelMarketplace, tmp_path: Path
    ) -> None:
        src = tmp_path / "weights.bin"
        src.write_bytes(b"fake-weights")
        model_id = marketplace.publish_model(_metadata(model_id="file-model"), str(src))
        model = marketplace.get_model(model_id)
        assert model is not None
        assert model.file_hash
        assert model.file_size_mb > 0
        assert model.file_url.startswith("local://")
        with pytest.raises(FileNotFoundError):
            marketplace.publish_model(_metadata(model_id="ghost"), str(tmp_path / "nope.bin"))

    def test_persistence_round_trip(
        self, tmp_path: Path, economy: TokenEconomy, network: FakeNetwork
    ) -> None:
        storage = str(tmp_path / "market")
        first = ModelMarketplace(economy, network, storage_dir=storage)  # type: ignore[arg-type]
        first.publish_model(_metadata())
        second = ModelMarketplace(economy, network, storage_dir=storage)  # type: ignore[arg-type]
        model = second.get_model("model-1")
        assert model is not None
        assert model.name == "Tiny LLM"
        assert [m.model_id for m in second.search_models(query="tiny")] == ["model-1"]


class TestReviews:
    def test_add_review_updates_rating(self, marketplace: ModelMarketplace) -> None:
        marketplace.publish_model(_metadata())
        marketplace.add_review("model-1", "aiReviewer1", 5, "Great", "Works well")
        marketplace.add_review("model-1", "aiReviewer2", 3, "Okay", "Meh")
        model = marketplace.get_model("model-1")
        assert model is not None
        assert model.rating == 4.0
        assert model.review_count == 2
        reviews = marketplace.get_reviews("model-1")
        assert len(reviews) == 2
        assert marketplace.vote_review_helpful("model-1", reviews[0].review_id, "aiVoter") is True
        assert marketplace.vote_review_helpful("model-1", "missing", "aiVoter") is False

    def test_review_validation(self, marketplace: ModelMarketplace) -> None:
        marketplace.publish_model(_metadata())
        with pytest.raises(ValueError, match="Rating must be 1-5"):
            marketplace.add_review("model-1", "aiReviewer1", 6, "Too high", "x")
        with pytest.raises(ValueError, match="not found"):
            marketplace.add_review("missing", "aiReviewer1", 5, "x", "y")
        marketplace.add_review("model-1", "aiReviewer1", 4, "Good", "ok")
        with pytest.raises(ValueError, match="already reviewed"):
            marketplace.add_review("model-1", "aiReviewer1", 4, "Again", "dup")


class TestAccessAndStats:
    def test_free_tier_and_author_access(self, marketplace: ModelMarketplace) -> None:
        marketplace.publish_model(_metadata(free_tier_limit=5))
        assert marketplace.has_access("model-1", "aiAliceSeller") is True
        assert marketplace.has_access("model-1", "aiStranger") is True
        assert marketplace.has_access("missing", "aiStranger") is False

    def test_paid_model_without_purchase_has_no_access(self, marketplace: ModelMarketplace) -> None:
        marketplace.publish_model(_metadata())
        assert marketplace.has_access("model-1", "aiStranger") is False

    def test_stats(self, marketplace: ModelMarketplace) -> None:
        marketplace.publish_model(_metadata())
        marketplace.add_review("model-1", "aiReviewer1", 5, "Great", "ok")
        stats = marketplace.get_marketplace_stats()
        assert stats["total_models"] == 1
        assert stats["total_reviews"] == 1
        assert stats["categories"] == {"llm": 1}
        author_stats = marketplace.get_author_stats("aiAliceSeller")
        assert author_stats["model_count"] == 1
        assert author_stats["average_rating"] == 5.0
        assert marketplace.get_author_stats("aiNobody")["model_count"] == 0


class TestPurchaseFlow:
    def test_purchase_grants_access_and_pays_seller(
        self, marketplace: ModelMarketplace, economy: TokenEconomy
    ) -> None:
        marketplace.publish_model(_metadata())
        # Full purchase costs price_per_inference * 1_000_000 (+1% fee).
        buyer = _fund(economy, b"buyer-pubkey", amount=20_000_000)
        seller_before = economy.get_balance("aiAliceSeller")
        purchase = _run(marketplace.purchase_model("model-1", buyer))
        assert purchase.amount == 10 * 1_000_000
        assert marketplace.has_access("model-1", buyer) is True
        assert economy.get_balance("aiAliceSeller") > seller_before
        model = marketplace.get_model("model-1")
        assert model is not None
        assert model.downloads == 1
        with pytest.raises(ValueError, match="Already purchased"):
            _run(marketplace.purchase_model("model-1", buyer))

    def test_cannot_purchase_own_model(self, marketplace: ModelMarketplace, economy: TokenEconomy) -> None:
        marketplace.publish_model(_metadata())
        with pytest.raises(ValueError, match="own model"):
            _run(marketplace.purchase_model("model-1", "aiAliceSeller"))

    def test_subscription_lifecycle(self, marketplace: ModelMarketplace, economy: TokenEconomy) -> None:
        marketplace.publish_model(_metadata())
        subscriber = _fund(economy, b"subscriber-pubkey")
        sub = marketplace.subscribe_to_model("model-1", subscriber)
        assert sub.active is True
        assert marketplace.has_access("model-1", subscriber) is True
        assert marketplace.cancel_subscription(sub.subscription_id, subscriber) is True
        assert marketplace.has_access("model-1", subscriber) is False
        assert marketplace.cancel_subscription(sub.subscription_id, "aiStranger") is False


class TestLazyAiohttp:
    def test_marketplace_api_requires_aiohttp_when_missing(
        self, marketplace: ModelMarketplace
    ) -> None:
        from distributed_ai.marketplace import MarketplaceAPI

        if importlib.util.find_spec("aiohttp") is None:
            with pytest.raises(ImportError, match="aiohttp"):
                MarketplaceAPI(marketplace)
        else:  # pragma: no cover - environment dependent
            api = MarketplaceAPI(marketplace)
            assert api.app is not None


@pytest.mark.skipif(
    importlib.util.find_spec("aiohttp") is None,
    reason="requires aiohttp (pip install -e .[distributed])",
)
class TestMarketplaceApiHttp:
    """Real HTTP tests for MarketplaceAPI via aiohttp test utilities."""

    def test_crud_and_reviews_over_http(self, marketplace: ModelMarketplace) -> None:
        from dataclasses import asdict

        from aiohttp.test_utils import TestClient, TestServer

        from distributed_ai.marketplace import MarketplaceAPI

        api = MarketplaceAPI(marketplace)

        async def scenario() -> None:
            client = TestClient(TestServer(api.app))
            await client.start_server()
            try:
                # Create: enum fields must be sent as their raw values.
                payload = asdict(_metadata())
                payload["category"] = ModelCategory.LLM.value
                payload["format"] = ModelFormat.GGUF.value
                payload["license"] = LicenseType.MIT.value
                resp = await client.post("/api/models", json=payload)
                assert resp.status == 200
                assert (await resp.json())["model_id"] == "model-1"

                # List + get
                resp = await client.get("/api/models")
                assert resp.status == 200
                assert (await resp.json())["models"][0]["name"] == "Tiny LLM"
                resp = await client.get("/api/models/model-1")
                assert resp.status == 200
                assert (await resp.json())["author"] == "alice"
                resp = await client.get("/api/models/missing")
                assert resp.status == 404

                # Update (author only)
                resp = await client.put(
                    "/api/models/model-1",
                    json={"description": "Updated desc", "author_address": "aiAliceSeller"},
                )
                assert resp.status == 200
                resp = await client.get("/api/models/model-1")
                assert (await resp.json())["description"] == "Updated desc"

                # Review flow
                resp = await client.post(
                    "/api/models/model-1/reviews",
                    json={
                        "reviewer_address": "aiBobReviewer",
                        "rating": 5,
                        "title": "Great",
                        "content": "Works well",
                    },
                )
                assert resp.status == 200
                resp = await client.get("/api/models/model-1/reviews")
                reviews = (await resp.json())["reviews"]
                assert reviews[0]["rating"] == 5

                # Stats reflect the published model
                resp = await client.get("/api/stats")
                stats = await resp.json()
                assert stats["total_models"] == 1
            finally:
                await client.close()

        _run(scenario())

    def test_delete_requires_author(self, marketplace: ModelMarketplace) -> None:
        from aiohttp.test_utils import TestClient, TestServer

        from distributed_ai.marketplace import MarketplaceAPI

        marketplace.publish_model(_metadata())
        api = MarketplaceAPI(marketplace)

        async def scenario() -> None:
            client = TestClient(TestServer(api.app))
            await client.start_server()
            try:
                resp = await client.delete(
                    "/api/models/model-1", headers={"X-User-Address": "aiMallory"}
                )
                assert resp.status == 403
                resp = await client.delete(
                    "/api/models/model-1", headers={"X-User-Address": "aiAliceSeller"}
                )
                assert resp.status == 200
                resp = await client.get("/api/models/model-1")
                assert resp.status == 404
            finally:
                await client.close()

        _run(scenario())

    def test_purchase_and_subscription_over_http(
        self, marketplace: ModelMarketplace, economy: TokenEconomy
    ) -> None:
        from aiohttp.test_utils import TestClient, TestServer

        from distributed_ai.marketplace import MarketplaceAPI

        marketplace.publish_model(_metadata(price_per_inference=10))
        buyer = _fund(economy, b"http-buyer-pubkey", amount=20_000_000)
        seller_before = economy.accounts["aiAliceSeller"].balance
        api = MarketplaceAPI(marketplace)

        async def scenario() -> None:
            client = TestClient(TestServer(api.app))
            await client.start_server()
            try:
                # Purchase requires a funded buyer; price is charged in full.
                resp = await client.post(
                    "/api/purchase",
                    json={"model_id": "model-1", "buyer_address": buyer},
                )
                assert resp.status == 200
                purchase = await resp.json()
                assert purchase["model_id"] == "model-1"
                assert purchase["buyer_address"] == buyer
                assert purchase["amount"] == 10_000_000

                # Seller receives the full price (the 1% fee is charged to
                # the buyer by TokenEconomy.transfer), plus the compute
                # reward granted by purchase_model (1000 units).
                assert economy.accounts["aiAliceSeller"].balance - seller_before == 10_000_000 + 1000

                # Purchase history lists the buyer
                resp = await client.get("/api/purchases", params={"user": buyer})
                assert resp.status == 200
                history = (await resp.json())["purchases"]
                assert len(history) == 1
                assert history[0]["model_id"] == "model-1"

                # Subscription lifecycle: subscribe, then cancel.
                resp = await client.post(
                    "/api/subscribe",
                    json={"model_id": "model-1", "subscriber_address": buyer, "plan_id": "pro"},
                )
                assert resp.status == 200
                sub = await resp.json()
                assert sub["subscriber_address"] == buyer
                assert sub["model_id"] == "model-1"
                assert marketplace.subscriptions[sub["subscription_id"]].subscriber_address == buyer

                resp = await client.delete(
                    f"/api/subscribe/{sub['subscription_id']}",
                    headers={"X-User-Address": buyer},
                )
                assert resp.status == 200
                # Cancellation deactivates the subscription (record retained).
                assert marketplace.subscriptions[sub["subscription_id"]].active is False
            finally:
                await client.close()

        _run(scenario())

    def test_purchase_errors_over_http(self, marketplace: ModelMarketplace) -> None:
        from aiohttp.test_utils import TestClient, TestServer

        from distributed_ai.marketplace import MarketplaceAPI

        marketplace.publish_model(_metadata())
        api = MarketplaceAPI(marketplace)

        async def scenario() -> None:
            client = TestClient(TestServer(api.app))
            await client.start_server()
            try:
                # Unknown model -> 404
                resp = await client.post(
                    "/api/purchase",
                    json={"model_id": "missing", "buyer_address": "aiBob"},
                )
                assert resp.status == 404

                # Own model -> 400
                resp = await client.post(
                    "/api/purchase",
                    json={"model_id": "model-1", "buyer_address": "aiAliceSeller"},
                )
                assert resp.status == 400
                assert "own model" in (await resp.json())["error"]
            finally:
                await client.close()

        _run(scenario())

    def test_search_trending_and_author_stats_over_http(
        self, marketplace: ModelMarketplace
    ) -> None:
        from aiohttp.test_utils import TestClient, TestServer

        from distributed_ai.marketplace import MarketplaceAPI

        marketplace.publish_model(_metadata())
        marketplace.publish_model(
            _metadata(
                model_id="model-2",
                name="Vision Tiny",
                description="A tiny vision model",
                category=ModelCategory.VISION,
                tags=["vision", "tiny"],
                price_per_inference=5,
            )
        )
        marketplace.add_review("model-1", "aiReviewer1", 5, "Great", "ok")
        api = MarketplaceAPI(marketplace)

        async def scenario() -> None:
            client = TestClient(TestServer(api.app))
            await client.start_server()
            try:
                # Search delegates to list_models; the query param is `q`.
                resp = await client.get("/api/models/search", params={"q": "tiny"})
                assert resp.status == 200
                names = {m["name"] for m in (await resp.json())["models"]}
                assert names == {"Tiny LLM", "Vision Tiny"}

                resp = await client.get("/api/models/search", params={"q": "nope"})
                assert (await resp.json())["models"] == []

                # Category filter goes through the search index.
                resp = await client.get("/api/models", params={"category": "vision"})
                assert [m["model_id"] for m in (await resp.json())["models"]] == ["model-2"]

                # Trending: reviewed model-1 (rating 5) outranks model-2 (rating 0).
                resp = await client.get("/api/models/trending", params={"limit": "1"})
                assert resp.status == 200
                trending = (await resp.json())["models"]
                assert len(trending) == 1
                assert trending[0]["model_id"] == "model-1"

                # Author stats: alice authored both models.
                resp = await client.get("/api/authors/aiAliceSeller/stats")
                assert resp.status == 200
                stats = await resp.json()
                assert stats["model_count"] == 2
                assert set(stats["models"]) == {"model-1", "model-2"}
                # Only model-1 has a rating (5.0); model-2 rating 0 is excluded.
                assert stats["average_rating"] == 5.0

                resp = await client.get("/api/authors/aiNobody/stats")
                assert (await resp.json())["model_count"] == 0
            finally:
                await client.close()

        _run(scenario())

    def test_update_and_vote_over_http(self, marketplace: ModelMarketplace) -> None:
        from aiohttp.test_utils import TestClient, TestServer

        from distributed_ai.marketplace import MarketplaceAPI

        marketplace.publish_model(_metadata())
        marketplace.add_review("model-1", "aiReviewer1", 4, "Good", "ok")
        api = MarketplaceAPI(marketplace)

        async def scenario() -> None:
            client = TestClient(TestServer(api.app))
            await client.start_server()
            try:
                # Update of an unknown model -> 404.
                resp = await client.put("/api/models/missing", json={"name": "x"})
                assert resp.status == 404

                # Update applies only whitelisted fields; identity is protected.
                resp = await client.put(
                    "/api/models/model-1",
                    json={"name": "Renamed", "model_id": "hacked", "author_address": "aiMallory"},
                )
                assert resp.status == 200
                model = marketplace.get_model("model-1")
                assert model is not None
                assert model.name == "Renamed"
                assert model.author_address == "aiAliceSeller"

                # Vote endpoint acknowledges (handler is a stub by design).
                review_id = marketplace.get_reviews("model-1")[0].review_id
                resp = await client.post(f"/api/reviews/{review_id}/helpful")
                assert resp.status == 200
                assert (await resp.json())["success"] is True
            finally:
                await client.close()

        _run(scenario())
