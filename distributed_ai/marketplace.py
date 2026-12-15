"""
Model Marketplace for Distributed AI Network

A decentralized marketplace for discovering, sharing, and monetizing AI models.
Includes model registry, pricing, ratings, and smart contract integration.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from .incentives import TokenEconomy
    from .network import P2PNetwork
from collections import defaultdict

try:
    from aiohttp import web
except ImportError:  # pragma: no cover - exercised only without aiohttp
    web = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)


class ModelCategory(Enum):
    """Model categories for classification"""
    LLM = "llm"                    # Large Language Models
    EMBEDDING = "embedding"        # Text embeddings
    VISION = "vision"              # Computer vision
    AUDIO = "audio"                # Audio processing
    MULTIMODAL = "multimodal"      # Multi-modal models
    CODE = "code"                  # Code generation
    RL = "rl"                      # Reinforcement learning
    OTHER = "other"


class ModelFormat(Enum):
    """Model file formats"""
    PYTORCH = "pytorch"
    ONNX = "onnx"
    TENSORFLOW = "tensorflow"
    GGUF = "gguf"
    SAFETENSORS = "safetensors"
    GGML = "ggml"


class LicenseType(Enum):
    """Model license types"""
    APACHE_2 = "apache-2.0"
    MIT = "mit"
    GPL_3 = "gpl-3.0"
    BSD_3 = "bsd-3-clause"
    CUSTOM = "custom"
    PROPRIETARY = "proprietary"


@dataclass(slots=True)
class ModelMetadata:
    """Model metadata for marketplace listing"""
    model_id: str
    name: str
    description: str
    version: str
    author: str
    author_address: str  # Blockchain address
    category: ModelCategory
    format: ModelFormat
    license: LicenseType
    tags: list[str] = field(default_factory=list)

    # Technical specs
    parameter_count: int = 0
    model_size_mb: float = 0.0
    context_length: int = 0
    vocabulary_size: int = 0
    architecture: str = ""

    # Requirements
    min_ram_gb: float = 0.0
    min_vram_gb: float = 0.0
    recommended_gpu: str = ""

    # Pricing
    price_per_inference: int = 0  # In smallest token unit
    price_per_million_tokens: int = 0
    free_tier_limit: int = 0

    # File info
    file_hash: str = ""  # SHA256 of model file
    file_url: str = ""   # Download URL (IPFS, HTTP, etc.)
    file_size_mb: float = 0.0

    # Marketplace
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    downloads: int = 0
    rating: float = 0.0
    review_count: int = 0

    # Sharding
    is_sharded: bool = False
    shard_count: int = 1
    shard_size_mb: float = 0.0

    # Verification
    verified: bool = False
    verification_hash: str = ""
    benchmark_results: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ModelReview:
    """User review for a model"""
    review_id: str
    model_id: str
    reviewer_address: str
    rating: int  # 1-5
    title: str
    content: str
    timestamp: float
    verified_purchase: bool = False
    helpful_votes: int = 0


@dataclass(slots=True)
class PurchaseRecord:
    """Record of model purchase/access"""
    purchase_id: str
    model_id: str
    buyer_address: str
    seller_address: str
    amount: int
    token_amount: int
    purchase_type: str  # "full", "subscription", "pay_per_use"
    timestamp: float
    access_expires: float | None = None
    tx_hash: str = ""


@dataclass(slots=True)
class ModelSubscription:
    """Subscription to a model"""
    subscription_id: str
    model_id: str
    subscriber_address: str
    plan_id: str
    price_per_month: int
    tokens_per_month: int
    start_date: float
    end_date: float | None = None
    active: bool = True
    auto_renew: bool = True


class ModelMarketplace:
    """
    Decentralized model marketplace for discovering, sharing, and monetizing models.
    """

    def __init__(self,
                 token_economy: "TokenEconomy",
                 network: "P2PNetwork",
                 storage_dir: str = "./marketplace"):

        self.token_economy = token_economy
        self.network = network
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)

        # Model registry
        self.models: dict[str, ModelMetadata] = {}
        self.reviews: dict[str, list[ModelReview]] = defaultdict(list)
        self.purchases: dict[str, PurchaseRecord] = {}
        self.subscriptions: dict[str, ModelSubscription] = {}

        # Search index
        self.search_index: dict[str, set[str]] = defaultdict(set)  # tag -> model_ids

        # Load persisted data
        self._load_data()

    def _load_data(self) -> None:
        """Load marketplace data from disk"""
        models_file = self.storage_dir / "models.json"
        if models_file.exists():
            try:
                with open(models_file, "r") as f:
                    data = json.load(f)
                    for model_data in data.get("models", []):
                        model = ModelMetadata(**model_data)
                        self.models[model.model_id] = model
                        self._index_model(model)
            except Exception as e:
                logger.error(f"Failed to load models: {e}")

        reviews_file = self.storage_dir / "reviews.json"
        if reviews_file.exists():
            try:
                with open(reviews_file, "r") as f:
                    data = json.load(f)
                    for review_data in data.get("reviews", []):
                        review = ModelReview(**review_data)
                        self.reviews[review.model_id].append(review)
            except Exception as e:
                logger.error(f"Failed to load reviews: {e}")

        purchases_file = self.storage_dir / "purchases.json"
        if purchases_file.exists():
            try:
                with open(purchases_file, "r") as f:
                    data = json.load(f)
                    for purchase_data in data.get("purchases", []):
                        purchase = PurchaseRecord(**purchase_data)
                        self.purchases[purchase.purchase_id] = purchase
            except Exception as e:
                logger.error(f"Failed to load purchases: {e}")

    def _save_models(self) -> None:
        """Save models to disk"""
        models_file = self.storage_dir / "models.json"
        data = {
            "models": [self._model_to_dict(m) for m in self.models.values()],
            "updated_at": time.time()
        }
        with open(models_file, "w") as f:
            json.dump(data, f, indent=2)

    def _save_reviews(self) -> None:
        """Save reviews to disk"""
        reviews_file = self.storage_dir / "reviews.json"
        data = {
            "reviews": [self._review_to_dict(r) for reviews in self.reviews.values() for r in reviews],
            "updated_at": time.time()
        }
        with open(reviews_file, "w") as f:
            json.dump(data, f, indent=2)

    def _save_purchases(self) -> None:
        """Save purchases to disk"""
        purchases_file = self.storage_dir / "purchases.json"
        data = {
            "purchases": [self._purchase_to_dict(p) for p in self.purchases.values()],
            "updated_at": time.time()
        }
        with open(purchases_file, "w") as f:
            json.dump(data, f, indent=2)

    def _model_to_dict(self, model: ModelMetadata) -> dict[str, Any]:
        return {
            "model_id": model.model_id,
            "name": model.name,
            "description": model.description,
            "version": model.version,
            "author": model.author,
            "author_address": model.author_address,
            "category": model.category.value,
            "format": model.format.value,
            "license": model.license.value,
            "tags": model.tags,
            "parameter_count": model.parameter_count,
            "model_size_mb": model.model_size_mb,
            "context_length": model.context_length,
            "vocabulary_size": model.vocabulary_size,
            "architecture": model.architecture,
            "min_ram_gb": model.min_ram_gb,
            "min_vram_gb": model.min_vram_gb,
            "recommended_gpu": model.recommended_gpu,
            "price_per_inference": model.price_per_inference,
            "price_per_million_tokens": model.price_per_million_tokens,
            "free_tier_limit": model.free_tier_limit,
            "file_hash": model.file_hash,
            "file_url": model.file_url,
            "file_size_mb": model.file_size_mb,
            "created_at": model.created_at,
            "updated_at": model.updated_at,
            "downloads": model.downloads,
            "rating": model.rating,
            "review_count": model.review_count,
            "is_sharded": model.is_sharded,
            "shard_count": model.shard_count,
            "shard_size_mb": model.shard_size_mb,
            "verified": model.verified,
            "verification_hash": model.verification_hash,
            "benchmark_results": model.benchmark_results
        }

    def _review_to_dict(self, review: ModelReview) -> dict[str, Any]:
        return {
            "review_id": review.review_id,
            "model_id": review.model_id,
            "reviewer_address": review.reviewer_address,
            "rating": review.rating,
            "title": review.title,
            "content": review.content,
            "timestamp": review.timestamp,
            "verified_purchase": review.verified_purchase,
            "helpful_votes": review.helpful_votes
        }

    def _purchase_to_dict(self, purchase: PurchaseRecord) -> dict[str, Any]:
        return {
            "purchase_id": purchase.purchase_id,
            "model_id": purchase.model_id,
            "buyer_address": purchase.buyer_address,
            "seller_address": purchase.seller_address,
            "amount": purchase.amount,
            "token_amount": purchase.token_amount,
            "purchase_type": purchase.purchase_type,
            "timestamp": purchase.timestamp,
            "access_expires": purchase.access_expires,
            "tx_hash": purchase.tx_hash
        }

    def _index_model(self, model: ModelMetadata) -> None:
        """Add model to search index"""
        # Index by tags
        for tag in model.tags:
            self.search_index[tag.lower()].add(model.model_id)

        # Index by category
        self.search_index[f"category:{model.category.value}"].add(model.model_id)

        # Index by author
        self.search_index[f"author:{model.author_address}"].add(model.model_id)

        # Index by format
        self.search_index[f"format:{model.format.value}"].add(model.model_id)

    def _remove_from_index(self, model: ModelMetadata) -> None:
        """Remove model from search index"""
        for tag in model.tags:
            self.search_index[tag.lower()].discard(model.model_id)
        self.search_index[f"category:{model.category.value}"].discard(model.model_id)
        self.search_index[f"author:{model.author_address}"].discard(model.model_id)
        self.search_index[f"format:{model.format.value}"].discard(model.model_id)

    def publish_model(self, metadata: ModelMetadata, model_file_path: str | None = None) -> str:
        """Publish a model to the marketplace"""
        # Validate metadata
        if not metadata.name or not metadata.author:
            raise ValueError("Model name and author are required")

        if metadata.model_id in self.models:
            raise ValueError(f"Model {metadata.model_id} already exists")

        # Verify file if provided
        if model_file_path:
            file_path = Path(model_file_path)
            if file_path.exists():
                metadata.file_hash = self._compute_file_hash(file_path)
                metadata.file_size_mb = file_path.stat().st_size / (1024 * 1024)

                # Copy to marketplace storage
                dest = self.storage_dir / "models" / f"{metadata.model_id}{file_path.suffix}"
                dest.parent.mkdir(parents=True, exist_ok=True)
                import shutil
                shutil.copy2(file_path, dest)
                metadata.file_url = f"local://{dest}"
            else:
                raise FileNotFoundError(f"Model file not found: {model_file_path}")

        # Generate model ID if not provided
        if not metadata.model_id:
            metadata.model_id = self._generate_model_id(metadata)

        # Set timestamps
        metadata.created_at = time.time()
        metadata.updated_at = time.time()

        # Verify model file if hash provided
        if metadata.file_hash and model_file_path:
            actual_hash = self._compute_file_hash(model_file_path)
            if actual_hash != metadata.file_hash:
                raise ValueError("File hash mismatch")

        # Store model
        self.models[metadata.model_id] = metadata
        self._index_model(metadata)
        self._save_models()

        # Broadcast to network (best effort: sync callers may have no loop)
        self._schedule_broadcast(self._broadcast_model_listing(metadata))

        logger.info(f"Published model: {metadata.model_id} by {metadata.author}")
        return metadata.model_id

    def _generate_model_id(self, metadata: ModelMetadata) -> str:
        """Generate unique model ID"""
        content = f"{metadata.author}{metadata.name}{metadata.version}{time.time()}"
        return hashlib.sha256(content.encode()).hexdigest()[:16]

    def _compute_file_hash(self, file_path: str | Path) -> str:
        """Compute SHA256 hash of file"""
        sha256 = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                sha256.update(chunk)
        return sha256.hexdigest()

    def _schedule_broadcast(self, coro: Any) -> None:
        """Schedule a broadcast coroutine if an event loop is running.

        `publish_model`/`update_model` are synchronous APIs, so callers may
        not have a running loop. Without one the broadcast is skipped (and
        the coroutine closed) instead of raising RuntimeError.
        """
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            coro.close()
            return
        asyncio.create_task(coro)

    async def _broadcast_model_listing(self, metadata: ModelMetadata) -> None:
        """Broadcast model listing to network"""
        await self.network.broadcast("marketplace_model_list", {
            "model_id": metadata.model_id,
            "name": metadata.name,
            "author": metadata.author,
            "author_address": metadata.author_address,
            "category": metadata.category.value,
            "tags": metadata.tags,
            "price_per_inference": metadata.price_per_inference,
            "timestamp": metadata.created_at
        })

    def update_model(self, model_id: str, updates: dict[str, Any]) -> bool:
        """Update model metadata"""
        if model_id not in self.models:
            return False

        model = self.models[model_id]
        self._remove_from_index(model)

        # Apply updates
        for key, value in updates.items():
            if hasattr(model, key) and key not in ["model_id", "created_at", "author_address"]:
                setattr(model, key, value)

        model.updated_at = time.time()
        self._index_model(model)
        self._save_models()

        self._schedule_broadcast(self._broadcast_model_update(model))
        return True

    async def _broadcast_model_update(self, model: ModelMetadata) -> None:
        await self.network.broadcast("marketplace_model_update", {
            "model_id": model.model_id,
            "updates": {k: getattr(model, k) for k in ["name", "description", "price_per_inference", "rating"]}
        })

    async def delete_model(self, model_id: str, requester_address: str) -> bool:
        """Delete a model (only by author)"""
        if model_id not in self.models:
            return False

        model = self.models[model_id]
        if model.author_address != requester_address:
            raise PermissionError("Only author can delete model")

        self._remove_from_index(model)
        del self.models[model_id]
        self._save_models()

        # Remove associated data
        self.reviews.pop(model_id, None)
        self._save_reviews()

        # Broadcast deletion
        await self.network.broadcast("marketplace_model_delete", {"model_id": model_id})
        return True

    def search_models(self,
                      query: str = "",
                      category: ModelCategory | None = None,
                      tags: list[str] | None = None,
                      author: str | None = None,
                      format: ModelFormat | None = None,
                      min_rating: float = 0.0,
                      max_price: int | None = None,
                      verified_only: bool = False,
                      sort_by: str = "relevance",  # relevance, rating, downloads, price, recent
                      limit: int = 20,
                      offset: int = 0) -> list[ModelMetadata]:
        """Search models in marketplace"""
        candidates = set(self.models.keys())

        # Filter by query
        if query:
            query_lower = query.lower()
            matched = set()
            for model_id, model in self.models.items():
                if (query_lower in model.name.lower() or
                    query_lower in model.description.lower() or
                    query_lower in model.author.lower() or
                        any(query_lower in tag.lower() for tag in model.tags)):
                    matched.add(model_id)
            candidates &= matched

        # Filter by category
        if category:
            candidates &= self.search_index.get(f"category:{category.value}", set())

        # Filter by tags
        if tags:
            for tag in tags:
                candidates &= self.search_index.get(tag.lower(), set())

        # Filter by author
        if author:
            candidates &= self.search_index.get(f"author:{author}", set())

        # Filter by format
        if format:
            candidates &= self.search_index.get(f"format:{format.value}", set())

        # Filter by rating
        candidates = {m for m in candidates if self.models[m].rating >= min_rating}

        # Filter by price
        if max_price is not None:
            candidates = {m for m in candidates if self.models[m].price_per_inference <= max_price}

        # Filter verified
        if verified_only:
            candidates = {m for m in candidates if self.models[m].verified}

        # Sort results
        results = [self.models[m] for m in candidates]

        if sort_by == "rating":
            results.sort(key=lambda m: m.rating, reverse=True)
        elif sort_by == "downloads":
            results.sort(key=lambda m: m.downloads, reverse=True)
        elif sort_by == "price":
            results.sort(key=lambda m: m.price_per_inference)
        elif sort_by == "recent":
            results.sort(key=lambda m: m.created_at, reverse=True)
        else:  # relevance - simple text match scoring
            if query:
                query_lower = query.lower()

                def score(m: ModelMetadata) -> int:
                    score = 0
                    if query_lower in m.name.lower():
                        score += 10
                    if query_lower in m.description.lower():
                        score += 5
                    if query_lower in m.author.lower():
                        score += 3
                    for tag in m.tags:
                        if query_lower in tag.lower():
                            score += 2
                    return score
                results.sort(key=score, reverse=True)

        return results[offset:offset + limit]

    def get_model(self, model_id: str) -> ModelMetadata | None:
        """Get model by ID"""
        return self.models.get(model_id)

    def get_trending_models(self, limit: int = 10) -> list[ModelMetadata]:
        """Get trending models based on recent downloads and ratings"""
        models = list(self.models.values())
        # Score: recent downloads + rating
        now = time.time()
        scores: dict[str, float] = {}
        for m in models:
            days_since_update = (now - m.updated_at) / 86400
            scores[m.model_id] = m.downloads / max(1, days_since_update) * m.rating

        models.sort(key=lambda m: scores[m.model_id], reverse=True)
        return models[:limit]

    def get_models_by_author(self, author_address: str) -> list[ModelMetadata]:
        """Get all models by an author"""
        return self.search_models(author=author_address, limit=100)

    # ============================================================================
    # Reviews
    # ============================================================================

    def add_review(self, model_id: str, reviewer_address: str, rating: int,
                   title: str, content: str, verified_purchase: bool = False) -> ModelReview:
        """Add a review for a model"""
        if model_id not in self.models:
            raise ValueError("Model not found")

        if not 1 <= rating <= 5:
            raise ValueError("Rating must be 1-5")

        # Check if user already reviewed
        for review in self.reviews[model_id]:
            if review.reviewer_address == reviewer_address:
                raise ValueError("User already reviewed this model")

        review = ModelReview(
            review_id=hashlib.sha256(f"{model_id}{reviewer_address}{time.time()}".encode()).hexdigest()[:16],
            model_id=model_id,
            reviewer_address=reviewer_address,
            rating=rating,
            title=title,
            content=content,
            timestamp=time.time(),
            verified_purchase=verified_purchase
        )

        self.reviews[model_id].append(review)
        self._save_reviews()

        # Update model rating
        self._update_model_rating(model_id)

        return review

    def _update_model_rating(self, model_id: str) -> None:
        """Update model's average rating"""
        if model_id not in self.models:
            return

        reviews = self.reviews[model_id]
        if not reviews:
            self.models[model_id].rating = 0.0
            self.models[model_id].review_count = 0
            return

        avg_rating = sum(r.rating for r in reviews) / len(reviews)
        self.models[model_id].rating = round(avg_rating, 2)
        self.models[model_id].review_count = len(reviews)
        self._save_models()

    def get_reviews(self, model_id: str, limit: int = 20) -> list[ModelReview]:
        """Get reviews for a model"""
        reviews = self.reviews.get(model_id, [])
        return sorted(reviews, key=lambda r: r.timestamp, reverse=True)[:limit]

    def vote_review_helpful(self, model_id: str, review_id: str, voter_address: str) -> bool:
        """Vote a review as helpful"""
        for review in self.reviews.get(model_id, []):
            if review.review_id == review_id:
                review.helpful_votes += 1
                self._save_reviews()
                return True
        return False

    # ============================================================================
    # Purchases & Subscriptions
    # ============================================================================

    async def purchase_model(self, model_id: str, buyer_address: str,
                             purchase_type: str = "full") -> PurchaseRecord:
        """Purchase a model"""
        model = self.models.get(model_id)
        if not model:
            raise ValueError("Model not found")

        if model.author_address == buyer_address:
            raise ValueError("Cannot purchase your own model")

        # Check if already purchased
        for purchase in self.purchases.values():
            if purchase.model_id == model_id and purchase.buyer_address == buyer_address:
                if purchase.purchase_type == "full":
                    raise ValueError("Already purchased this model")

        # Determine price
        if purchase_type == "full":
            amount = model.price_per_inference * 1000000  # Convert to base units
            token_amount = model.price_per_inference
            access_expires = None
        elif purchase_type == "subscription":
            # Monthly subscription
            amount = model.price_per_inference * 1000000 // 10  # 10% of full price per month
            token_amount = model.price_per_inference // 10
            access_expires = time.time() + 30 * 86400  # 30 days
        else:  # pay_per_use
            amount = model.price_per_inference * 1000000 // 100  # 1% per use
            token_amount = max(1, model.price_per_inference // 100)
            access_expires = None

        # Process payment via token economy
        tx = self.token_economy.transfer(
            buyer_address, model.author_address, amount, fee=amount // 100
        )

        # Create purchase record
        purchase = PurchaseRecord(
            purchase_id=hashlib.sha256(f"{model_id}{buyer_address}{time.time()}".encode()).hexdigest()[:16],
            model_id=model_id,
            buyer_address=buyer_address,
            seller_address=model.author_address,
            amount=amount,
            token_amount=token_amount,
            purchase_type=purchase_type,
            timestamp=time.time(),
            access_expires=access_expires,
            tx_hash=tx.tx_id
        )

        self.purchases[purchase.purchase_id] = purchase
        self._save_purchases()

        # Update model stats
        model = self.models[model_id]
        model.downloads += 1
        self._save_models()

        # Reward seller
        self.token_economy.reward_compute(model.author_address, 1, model_id)

        return purchase

    def has_access(self, model_id: str, user_address: str) -> bool:
        """Check if user has access to model"""
        model = self.models.get(model_id)
        if not model:
            return False

        # Author always has access
        if model.author_address == user_address:
            return True

        # Check purchases
        for purchase in self.purchases.values():
            if purchase.model_id == model_id and purchase.buyer_address == user_address:
                if purchase.purchase_type == "full":
                    return True
                elif purchase.purchase_type == "subscription":
                    if purchase.access_expires and purchase.access_expires > time.time():
                        return True
                elif purchase.purchase_type == "pay_per_use":
                    return True

        # Check subscriptions
        for sub in self.subscriptions.values():
            if sub.model_id == model_id and sub.subscriber_address == user_address and sub.active:
                if sub.end_date is None or sub.end_date > time.time():
                    return True

        # Check free tier
        if model.free_tier_limit > 0:
            # Track usage per user (simplified)
            return True  # Allow free tier access

        return False

    def subscribe_to_model(self, model_id: str, subscriber_address: str,
                           plan_id: str = "default") -> ModelSubscription:
        """Subscribe to a model"""
        model = self.models.get(model_id)
        if not model:
            raise ValueError("Model not found")

        subscription = ModelSubscription(
            subscription_id=hashlib.sha256(f"{model_id}{subscriber_address}{time.time()}".encode()).hexdigest()[:16],
            model_id=model_id,
            subscriber_address=subscriber_address,
            plan_id=plan_id,
            price_per_month=model.price_per_inference // 10,
            tokens_per_month=model.price_per_inference // 10,
            start_date=time.time()
        )

        self.subscriptions[subscription.subscription_id] = subscription

        # Process first payment
        self.token_economy.transfer(
            subscriber_address, model.author_address,
            subscription.price_per_month * 1000000,
            fee=subscription.price_per_month * 10000
        )

        return subscription

    def cancel_subscription(self, subscription_id: str, subscriber_address: str) -> bool:
        """Cancel a subscription"""
        sub = self.subscriptions.get(subscription_id)
        if not sub or sub.subscriber_address != subscriber_address:
            return False

        sub.active = False
        sub.end_date = time.time()
        return True

    # ============================================================================
    # Statistics & Analytics
    # ============================================================================

    def get_marketplace_stats(self) -> dict[str, Any]:
        """Get marketplace statistics"""
        total_models = len(self.models)
        total_downloads = sum(m.downloads for m in self.models.values())
        total_reviews = sum(len(r) for r in self.reviews.values())
        total_purchases = len(self.purchases)
        total_revenue = sum(p.amount for p in self.purchases.values())

        categories: dict[str, int] = defaultdict(int)
        for m in self.models.values():
            categories[m.category.value] += 1

        return {
            "total_models": total_models,
            "total_downloads": total_downloads,
            "total_reviews": total_reviews,
            "total_purchases": total_purchases,
            "total_revenue": total_revenue,
            "categories": dict(categories),
            "active_subscriptions": sum(1 for s in self.subscriptions.values() if s.active)
        }

    def get_author_stats(self, author_address: str) -> dict[str, Any]:
        """Get statistics for an author"""
        author_models = [m for m in self.models.values() if m.author_address == author_address]

        total_downloads = sum(m.downloads for m in author_models)
        total_revenue = sum(
            p.amount for p in self.purchases.values()
            if p.seller_address == author_address
        )

        avg_rating: float = 0
        if author_models:
            ratings = [m.rating for m in author_models if m.rating > 0]
            avg_rating = sum(ratings) / len(ratings) if ratings else 0

        return {
            "model_count": len(author_models),
            "total_downloads": total_downloads,
            "total_revenue": total_revenue,
            "average_rating": round(avg_rating, 2),
            "models": [m.model_id for m in author_models]
        }


# ============================================================================
# Smart Contract Integration (for blockchain-based marketplace)
# ============================================================================

class MarketplaceSmartContract:
    """
    Smart contract interface for on-chain marketplace operations.
    This would be deployed on a blockchain (Ethereum, Polygon, etc.)
    """

    CONTRACT_ABI = [
        {
            "inputs": [
                {"name": "modelId", "type": "string"},
                {"name": "name", "type": "string"},
                {"name": "description", "type": "string"},
                {"name": "price", "type": "uint256"},
                {"name": "ipfsHash", "type": "string"}
            ],
            "name": "listModel",
            "outputs": [{"name": "", "type": "bool"}],
            "type": "function"
        },
        {
            "inputs": [
                {"name": "modelId", "type": "string"},
                {"name": "buyer", "type": "address"}
            ],
            "name": "purchaseModel",
            "outputs": [{"name": "", "type": "bool"}],
            "type": "function"
        },
        {
            "inputs": [{"name": "modelId", "type": "string"}],
            "name": "getModelInfo",
            "outputs": [
                {"name": "name", "type": "string"},
                {"name": "price", "type": "uint256"},
                {"name": "owner", "type": "address"},
                {"name": "ipfsHash", "type": "string"}
            ],
            "type": "function"
        },
        {
            "anonymous": False,
            "inputs": [
                {"indexed": True, "name": "modelId", "type": "string"},
                {"indexed": True, "name": "seller", "type": "address"},
                {"name": "price", "type": "uint256"}
            ],
            "name": "ModelListed",
            "type": "event"
        },
        {
            "anonymous": False,
            "inputs": [
                {"indexed": True, "name": "modelId", "type": "string"},
                {"indexed": True, "name": "buyer", "type": "address"},
                {"indexed": True, "name": "seller", "type": "address"},
                {"name": "price", "type": "uint256"}
            ],
            "name": "ModelPurchased",
            "type": "event"
        }
    ]

    def __init__(self, contract_address: str, provider_url: str, private_key: str):
        self.contract_address = contract_address
        self.provider_url = provider_url
        self.private_key = private_key
        # Web3 connection would be initialized here

    async def list_model(self, metadata: ModelMetadata) -> str:
        """List model on-chain"""
        # Would call contract.listModel()
        # Returns transaction hash
        return ""

    async def purchase_model(self, model_id: str, buyer_address: str) -> str:
        """Purchase model on-chain"""
        # Would call contract.purchaseModel()
        return ""

    async def get_model_info(self, model_id: str) -> dict[str, Any]:
        """Get model info from contract"""
        # Would call contract.getModelInfo()
        return {}

    async def watch_events(self, event_name: str, callback: Callable[..., Any]) -> None:
        """Watch for contract events"""
        # Would set up event listeners
        pass


# ============================================================================
# Marketplace API Server
# ============================================================================

def _to_jsonable(obj: Any) -> Any:
    """Convert dataclasses/enums to JSON-serializable values for API responses."""
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, dict):
        return {key: _to_jsonable(value) for key, value in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_jsonable(value) for value in obj]
    if hasattr(obj, "__dataclass_fields__"):
        return _to_jsonable(asdict(obj))
    return obj


class MarketplaceAPI:
    """REST API for marketplace"""

    def __init__(self, marketplace: ModelMarketplace):
        if web is None:
            raise ImportError(
                "MarketplaceAPI requires aiohttp; install with: pip install -e .[distributed]"
            )
        self.marketplace = marketplace
        self.app = web.Application()
        self._setup_routes()

    def _setup_routes(self) -> None:
        self.app.router.add_get("/api/models", self.list_models)
        self.app.router.add_get("/api/models/{model_id}", self.get_model)
        self.app.router.add_post("/api/models", self.create_model)
        self.app.router.add_put("/api/models/{model_id}", self.update_model)
        self.app.router.add_delete("/api/models/{model_id}", self.delete_model)
        self.app.router.add_get("/api/models/search", self.search_models)
        self.app.router.add_get("/api/models/trending", self.trending_models)

        self.app.router.add_get("/api/models/{model_id}/reviews", self.get_reviews)
        self.app.router.add_post("/api/models/{model_id}/reviews", self.add_review)
        self.app.router.add_post("/api/reviews/{review_id}/helpful", self.vote_review)

        self.app.router.add_post("/api/purchase", self.purchase_model)
        self.app.router.add_post("/api/subscribe", self.subscribe_model)
        self.app.router.add_delete("/api/subscribe/{subscription_id}", self.cancel_subscription)
        self.app.router.add_get("/api/purchases", self.get_purchases)

        self.app.router.add_get("/api/stats", self.get_stats)
        self.app.router.add_get("/api/authors/{address}/stats", self.get_author_stats)

    async def list_models(self, request: web.Request) -> web.Response:
        query = request.query.get("q", "")
        category = request.query.get("category")
        tags = request.query.get("tags", "").split(",") if request.query.get("tags") else None
        author = request.query.get("author")
        format = request.query.get("format")
        min_rating = float(request.query.get("min_rating", 0))
        max_price = int(request.query.get("max_price", 0)) if request.query.get("max_price") else None
        verified = request.query.get("verified") == "true"
        sort_by = request.query.get("sort", "relevance")
        limit = int(request.query.get("limit", 20))
        offset = int(request.query.get("offset", 0))

        models = self.marketplace.search_models(
            query=query,
            category=ModelCategory(category) if category else None,
            tags=tags,
            author=author,
            format=ModelFormat(format) if format else None,
            min_rating=min_rating,
            max_price=max_price,
            verified_only=verified,
            sort_by=sort_by,
            limit=limit,
            offset=offset
        )
        return web.json_response({"models": [_to_jsonable(m) for m in models]})

    async def get_model(self, request: web.Request) -> web.Response:
        model_id = request.match_info["model_id"]
        model = self.marketplace.get_model(model_id)
        if not model:
            return web.json_response({"error": "Model not found"}, status=404)
        return web.json_response(_to_jsonable(model))

    async def create_model(self, request: web.Request) -> web.Response:
        try:
            data = await request.json()
            # JSON gives enum fields as raw strings; convert to enum members
            # before constructing ModelMetadata (publish/index use .value).
            if isinstance(data.get("category"), str):
                data["category"] = ModelCategory(data["category"])
            if isinstance(data.get("format"), str):
                data["format"] = ModelFormat(data["format"])
            if isinstance(data.get("license"), str):
                data["license"] = LicenseType(data["license"])
            metadata = ModelMetadata(**data)
            model_id = self.marketplace.publish_model(metadata)
            return web.json_response({"model_id": model_id, "success": True})
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def update_model(self, request: web.Request) -> web.Response:
        model_id = request.match_info["model_id"]
        data = await request.json()
        success = self.marketplace.update_model(model_id, data)
        if not success:
            return web.json_response({"error": "Model not found"}, status=404)
        return web.json_response({"success": True})

    async def delete_model(self, request: web.Request) -> web.Response:
        model_id = request.match_info["model_id"]
        # In real impl, verify authentication
        requester = request.headers.get("X-User-Address", "")
        try:
            success = await self.marketplace.delete_model(model_id, requester)
            if not success:
                return web.json_response({"error": "Model not found"}, status=404)
            return web.json_response({"success": True})
        except PermissionError as e:
            return web.json_response({"error": str(e)}, status=403)

    async def search_models(self, request: web.Request) -> web.Response:
        return await self.list_models(request)

    async def trending_models(self, request: web.Request) -> web.Response:
        limit = int(request.query.get("limit", 10))
        models = self.marketplace.get_trending_models(limit)
        return web.json_response({"models": [_to_jsonable(m) for m in models]})

    async def get_reviews(self, request: web.Request) -> web.Response:
        model_id = request.match_info["model_id"]
        limit = int(request.query.get("limit", 20))
        reviews = self.marketplace.get_reviews(model_id, limit)
        return web.json_response({"reviews": [_to_jsonable(r) for r in reviews]})

    async def add_review(self, request: web.Request) -> web.Response:
        model_id = request.match_info["model_id"]
        data = await request.json()
        try:
            review = self.marketplace.add_review(
                model_id=model_id,
                reviewer_address=data["reviewer_address"],
                rating=data["rating"],
                title=data["title"],
                content=data["content"],
                verified_purchase=data.get("verified_purchase", False)
            )
            return web.json_response(_to_jsonable(review))
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def vote_review(self, request: web.Request) -> web.Response:
        # Simplified - would need proper implementation
        return web.json_response({"success": True})

    async def purchase_model(self, request: web.Request) -> web.Response:
        data = await request.json()
        try:
            purchase = await self.marketplace.purchase_model(
                data["model_id"],
                data["buyer_address"],
                data.get("purchase_type", "full")
            )
            return web.json_response(_to_jsonable(purchase))
        except KeyError as e:
            return web.json_response({"error": str(e)}, status=404)
        except ValueError as e:
            status = 404 if "not found" in str(e).lower() else 400
            return web.json_response({"error": str(e)}, status=status)
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def subscribe_model(self, request: web.Request) -> web.Response:
        data = await request.json()
        try:
            sub = self.marketplace.subscribe_to_model(
                data["model_id"],
                data["subscriber_address"],
                data.get("plan_id", "default")
            )
            return web.json_response(_to_jsonable(sub))
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def cancel_subscription(self, request: web.Request) -> web.Response:
        sub_id = request.match_info["subscription_id"]
        subscriber = request.headers.get("X-User-Address", "")
        success = self.marketplace.cancel_subscription(sub_id, subscriber)
        if not success:
            return web.json_response({"error": "Subscription not found"}, status=404)
        return web.json_response({"success": True})

    async def get_purchases(self, request: web.Request) -> web.Response:
        user = request.query.get("user")
        purchases = [_to_jsonable(p) for p in self.marketplace.purchases.values()
                     if p.buyer_address == user or p.seller_address == user]
        return web.json_response({"purchases": purchases})

    async def get_stats(self, request: web.Request) -> web.Response:
        return web.json_response(self.marketplace.get_marketplace_stats())

    async def get_author_stats(self, request: web.Request) -> web.Response:
        address = request.match_info["address"]
        return web.json_response(self.marketplace.get_author_stats(address))


# Export
__all__ = [
    "ModelCategory",
    "ModelFormat",
    "LicenseType",
    "ModelMetadata",
    "ModelReview",
    "PurchaseRecord",
    "ModelSubscription",
    "ModelMarketplace",
    "MarketplaceSmartContract",
    "MarketplaceAPI",
]
