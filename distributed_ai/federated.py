"""
Federated Learning Support for Distributed AI Network

Enables collaborative model training across nodes without sharing raw data.
Implements FedAvg, FedProx, and secure aggregation protocols.
"""

# Annotations must stay lazy: this module imports fine without torch (the
# annotations below reference torch.Tensor/nn.Module, which would otherwise
# be evaluated at class/def time and crash when torch is set to None).
from __future__ import annotations

import asyncio
import logging
import secrets
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any, Callable, cast

if TYPE_CHECKING:
    from .network import P2PNetwork
from collections import defaultdict

try:
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
    from torch.utils.data import DataLoader

    HAS_TORCH = True
except ImportError:  # pragma: no cover - optional runtime dep
    torch = cast(Any, None)
    nn = cast(Any, None)
    F = cast(Any, None)
    DataLoader = cast(Any, None)  # type: ignore[misc]
    HAS_TORCH = False

logger = logging.getLogger(__name__)


def _require_torch() -> None:
    if not HAS_TORCH:
        raise ImportError(
            "torch is required for federated learning; install with `pip install torch`"
        )


class FederatedAlgorithm(Enum):
    """Federated learning algorithms"""
    FEDAVG = "fedavg"           # Federated Averaging
    FEDPROX = "fedprox"         # Federated Proximal
    SCAFFOLD = "scaffold"       # SCAFFOLD
    FEDOPT = "fedopt"           # Federated Optimization


class AggregationStrategy(Enum):
    """Model aggregation strategies"""
    WEIGHTED_AVERAGE = "weighted_average"      # Weighted by data size
    UNIFORM_AVERAGE = "uniform_average"        # Uniform average
    SECURE_AGG = "secure_aggregation"          # Secure aggregation
    MEDIAN = "median"                           # Coordinate-wise median
    TRIMMED_MEAN = "trimmed_mean"              # Trimmed mean


@dataclass(slots=True)
class FederatedConfig:
    """Configuration for federated learning round"""
    algorithm: FederatedAlgorithm = FederatedAlgorithm.FEDAVG
    aggregation: AggregationStrategy = AggregationStrategy.WEIGHTED_AVERAGE
    num_clients: int = 10
    clients_per_round: int = 5
    local_epochs: int = 5
    batch_size: int = 32
    learning_rate: float = 0.01
    momentum: float = 0.9
    weight_decay: float = 1e-4
    proximal_mu: float = 0.01  # For FedProx
    num_rounds: int = 100
    min_clients: int = 3
    dropout_rate: float = 0.1
    secure_aggregation: bool = True
    differential_privacy: bool = False
    dp_noise_multiplier: float = 1.0
    dp_max_grad_norm: float = 1.0


@dataclass(slots=True)
class ClientUpdate:
    """Model update from a client"""
    client_id: str
    round_num: int
    model_delta: dict[str, torch.Tensor]  # Parameter deltas
    num_samples: int
    loss: float
    accuracy: float
    training_time: float
    timestamp: float
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class FederatedRound:
    """Results from a federated learning round"""
    round_num: int
    participating_clients: list[str]
    aggregated_weights: dict[str, torch.Tensor]
    global_loss: float
    global_accuracy: float
    client_updates: list[ClientUpdate]
    round_time: float
    timestamp: float


class FederatedServer:
    """
    Federated learning server that coordinates training across clients.
    """

    def __init__(self,
                 model: nn.Module,
                 config: FederatedConfig | None = None,
                 device: str = "auto"):

        self.config = config or FederatedConfig()
        self.device = self._get_device(device)
        self.global_model = model.to(self.device)

        # State
        self.current_round = 0
        self.client_updates: dict[int, list[ClientUpdate]] = defaultdict(list)
        self.round_history: list[FederatedRound] = []
        self.client_registry: dict[str, dict[str, Any]] = {}  # client_id -> info

        # Secure aggregation
        self.secure_agg_keys: dict[str, bytes] = {}

        # Callbacks
        self.on_round_complete: Callable[..., Any] | None = None
        self.on_client_update: Callable[..., Any] | None = None

    def _get_device(self, device: str) -> torch.device:
        """Get torch device"""
        if device == "auto":
            return torch.device("cuda" if torch.cuda.is_available() else "cpu")
        return torch.device(device)

    def register_client(self, client_id: str, info: dict[str, Any] | None = None) -> None:
        """Register a client for federated learning"""
        self.client_registry[client_id] = {
            "info": info or {},
            "registered_at": time.time(),
            "last_seen": time.time(),
            "num_samples": 0,
            "total_updates": 0
        }
        logger.info(f"Registered client: {client_id}")

    def unregister_client(self, client_id: str) -> None:
        """Unregister a client"""
        self.client_registry.pop(client_id, None)
        logger.info(f"Unregistered client: {client_id}")

    def select_clients(self, num_clients: int | None = None) -> list[str]:
        """Select clients for training round"""
        available = list(self.client_registry.keys())
        if not available:
            return []

        num = num_clients or self.config.clients_per_round
        num = min(num, len(available))

        # Weighted selection based on data size and availability
        selected = secrets.SystemRandom().sample(available, num)
        return selected

    async def start_round(self, selected_clients: list[str] | None = None) -> FederatedRound:
        """Start a new federated learning round"""
        self.current_round += 1
        round_num = self.current_round

        # Select clients
        if selected_clients is None:
            selected_clients = self.select_clients()

        if len(selected_clients) < self.config.min_clients:
            logger.warning(f"Only {len(selected_clients)} clients available, minimum is {self.config.min_clients}")
            if len(selected_clients) == 0:
                raise ValueError("No clients available for training")

        logger.info(f"Starting round {round_num} with {len(selected_clients)} clients")

        # Send global model to selected clients
        global_weights = self._get_model_weights()

        # Send tasks to clients (simulated - in real impl, send via network)
        client_tasks = []
        for client_id in selected_clients:
            task = self._send_training_task(client_id, round_num, global_weights)
            client_tasks.append(task)

        # Wait for client updates
        client_updates = await asyncio.gather(*client_tasks, return_exceptions=True)

        # Process results
        valid_updates: list[ClientUpdate] = []
        for i, result in enumerate(client_updates):
            if isinstance(result, Exception):
                logger.error(f"Client {selected_clients[i]} failed: {result}")
            elif isinstance(result, ClientUpdate):
                valid_updates.append(result)

        # Aggregate updates
        aggregated_weights = await self._aggregate_updates(valid_updates, round_num)

        # Update global model
        self._set_model_weights(aggregated_weights)

        # Evaluate global model
        global_loss, global_accuracy = await self._evaluate_global_model()

        # Create round record
        round_record = FederatedRound(
            round_num=round_num,
            participating_clients=[u.client_id for u in valid_updates],
            aggregated_weights=aggregated_weights,
            global_loss=global_loss,
            global_accuracy=global_accuracy,
            client_updates=valid_updates,
            round_time=time.time() - time.time(),  # Placeholder
            timestamp=time.time()
        )

        self.round_history.append(round_record)

        # Callback
        if self.on_round_complete:
            await self.on_round_complete(round_record)

        logger.info(f"Round {round_num} complete: loss={global_loss:.4f}, acc={global_accuracy:.4f}")

        return round_record

    async def _send_training_task(self, client_id: str, round_num: int, global_weights: dict[str, torch.Tensor]) -> ClientUpdate | None:  # noqa: E501
        """Send training task to client (simulated)"""
        # In real implementation, send via network to client
        # For now, simulate local training

        # Simulate local training
        # In real implementation, this would be done on the client
        await asyncio.sleep(0.1)  # Simulate training time

        # Generate mock update (in real impl, client computes this)
        # For now, return a small random delta
        delta = {}
        for name, param in self.global_model.named_parameters():
            delta[name] = torch.randn_like(param) * 0.01

        return ClientUpdate(
            client_id=client_id,
            round_num=self.current_round,
            model_delta=delta,
            num_samples=100,  # Simulated
            loss=0.5,
            accuracy=0.8,
            training_time=10.0,
            timestamp=time.time()
        )

    async def _aggregate_updates(self, updates: list[ClientUpdate], round_num: int) -> dict[str, torch.Tensor]:
        """Aggregate client updates using configured strategy"""
        if not updates:
            return self._get_model_weights()

        if self.config.aggregation == AggregationStrategy.WEIGHTED_AVERAGE:
            return await self._weighted_average_aggregation(updates)
        elif self.config.aggregation == AggregationStrategy.UNIFORM_AVERAGE:
            return await self._uniform_average_aggregation(updates)
        elif self.config.aggregation == AggregationStrategy.SECURE_AGG:
            return await self._secure_aggregation(updates)
        elif self.config.aggregation == AggregationStrategy.MEDIAN:
            return await self._median_aggregation(updates)
        elif self.config.aggregation == AggregationStrategy.TRIMMED_MEAN:
            return await self._trimmed_mean_aggregation(updates)
        else:
            return await self._weighted_average_aggregation(updates)

    async def _weighted_average_aggregation(self, updates: list[ClientUpdate]) -> dict[str, torch.Tensor]:
        """FedAvg: weighted average by number of samples"""
        total_samples = sum(u.num_samples for u in updates)
        if total_samples == 0:
            return self._get_model_weights()

        aggregated = {}

        # Initialize with zeros
        for name in updates[0].model_delta:
            aggregated[name] = torch.zeros_like(list(updates[0].model_delta.values())[0])

        # Weighted sum
        for update in updates:
            weight = update.num_samples / total_samples
            for name, delta in update.model_delta.items():
                if name in aggregated:
                    aggregated[name] += delta.to(self.device) * weight

        # Apply to global model
        global_weights = self._get_model_weights()
        for name in global_weights:
            if name in aggregated:
                global_weights[name] += aggregated[name]

        return global_weights

    async def _uniform_average_aggregation(self, updates: list[ClientUpdate]) -> dict[str, torch.Tensor]:
        """Simple uniform average"""
        aggregated = {}

        for name in updates[0].model_delta:
            stacked = torch.stack([u.model_delta[name].to(self.device) for u in updates])
            aggregated[name] = stacked.mean(dim=0)

        global_weights = self._get_model_weights()
        for name in global_weights:
            if name in aggregated:
                global_weights[name] += aggregated[name]

        return global_weights

    async def _secure_aggregation(self, updates: list[ClientUpdate]) -> dict[str, torch.Tensor]:
        """Secure aggregation using additive secret sharing (simplified)"""
        # In real implementation, use proper secure aggregation protocol
        # For now, fall back to weighted average with noise
        result = await self._weighted_average_aggregation(updates)

        # Add differential privacy noise if enabled
        if self.config.differential_privacy:
            for name in result:
                noise = torch.normal(
                    0,
                    self.config.dp_noise_multiplier * self.config.dp_max_grad_norm,
                    size=result[name].shape,
                    device=self.device,
                )
                result[name] += noise

        return result

    async def _median_aggregation(self, updates: list[ClientUpdate]) -> dict[str, torch.Tensor]:
        """Coordinate-wise median aggregation (robust to outliers)"""
        aggregated = {}

        for name in updates[0].model_delta:
            stacked = torch.stack([u.model_delta[name].to(self.device) for u in updates])
            aggregated[name] = stacked.median(dim=0).values

        global_weights = self._get_model_weights()
        for name in global_weights:
            if name in aggregated:
                global_weights[name] += aggregated[name]

        return global_weights

    async def _trimmed_mean_aggregation(self, updates: list[ClientUpdate], trim_ratio: float = 0.1) -> dict[str, torch.Tensor]:  # noqa: E501
        """Trimmed mean aggregation (robust to outliers)"""
        n = len(updates)
        k = int(n * trim_ratio)

        aggregated = {}

        for name in updates[0].model_delta:
            stacked = torch.stack([u.model_delta[name].to(self.device) for u in updates])
            sorted_vals, _ = torch.sort(stacked, dim=0)
            trimmed = sorted_vals[k:n-k] if k > 0 else sorted_vals
            aggregated[name] = trimmed.mean(dim=0)

        global_weights = self._get_model_weights()
        for name in global_weights:
            if name in aggregated:
                global_weights[name] += aggregated[name]

        return global_weights

    def _get_model_weights(self) -> dict[str, torch.Tensor]:
        """Get current global model weights"""
        return {name: param.data.clone() for name, param in self.global_model.named_parameters()}

    def _set_model_weights(self, weights: dict[str, torch.Tensor]) -> None:
        """Set global model weights"""
        with torch.no_grad():
            for name, param in self.global_model.named_parameters():
                if name in weights:
                    param.data.copy_(weights[name].to(self.device))

    async def _evaluate_global_model(self) -> tuple[float, float]:
        """Evaluate global model (placeholder)"""
        # In real implementation, evaluate on validation set
        return 0.5, 0.8  # Placeholder


class FederatedClient:
    """
    Federated learning client that performs local training.
    """

    def __init__(self,
                 client_id: str,
                 model: nn.Module,
                 train_loader: DataLoader[Any],
                 config: FederatedConfig | None = None,
                 device: str = "auto"):

        self.client_id = client_id
        self.config = config or FederatedConfig()
        self.device = torch.device("cuda" if torch.cuda.is_available(
        ) else "cpu") if device == "auto" else torch.device(device)
        self.local_model = model.to(self.device)
        self.train_loader = train_loader
        self.optimizer = torch.optim.SGD(
            self.local_model.parameters(),
            lr=self.config.learning_rate,
            momentum=self.config.momentum,
            weight_decay=self.config.weight_decay
        )
        self.criterion = nn.CrossEntropyLoss()

    async def train_local(self, global_weights: dict[str, torch.Tensor],
                          round_num: int) -> ClientUpdate:
        """Perform local training"""
        start_time = time.time()

        # Load global weights
        self._load_weights(global_weights)

        # Local training
        self.local_model.train()
        total_loss = 0
        total_samples = 0
        correct = 0

        for epoch in range(self.config.local_epochs):
            epoch_loss = 0
            epoch_samples = 0

            for batch_idx, (data, target) in enumerate(self.train_loader):
                data, target = data.to(self.device), target.to(self.device)

                self.optimizer.zero_grad()
                output = self.local_model(data)
                loss = self.criterion(output, target)

                # FedProx regularization
                if self.config.algorithm == FederatedAlgorithm.FEDPROX:
                    proximal_term: Any = 0
                    for name, param in self.local_model.named_parameters():
                        proximal_term += (param - self.global_weights[name].to(self.device)).pow(2).sum()
                    loss += (self.config.proximal_mu / 2) * proximal_term

                loss.backward()

                # Gradient clipping for DP
                if self.config.differential_privacy:
                    torch.nn.utils.clip_grad_norm_(
                        self.local_model.parameters(),
                        self.config.dp_max_grad_norm
                    )

                self.optimizer.step()

                epoch_loss += loss.item() * data.size(0)
                epoch_samples += data.size(0)

                _, predicted = output.max(1)
                correct += predicted.eq(target).sum().item()

            total_loss += epoch_loss
            total_samples += epoch_samples

        # Compute model delta
        model_delta = {}
        for name, param in self.local_model.named_parameters():
            model_delta[name] = param.data - self.global_weights[name].to(self.device)

        # Add DP noise if enabled
        if self.config.differential_privacy:
            for name in model_delta:
                noise = torch.normal(
                    0,
                    self.config.dp_noise_multiplier * self.config.dp_max_grad_norm,
                    size=model_delta[name].shape,
                    device=self.device,
                )
                model_delta[name] += noise

        training_time = time.time() - start_time
        loss = total_loss / max(total_samples, 1)
        accuracy = correct / max(total_samples, 1)

        return ClientUpdate(
            client_id=self.client_id,
            round_num=round_num,
            model_delta=model_delta,
            num_samples=total_samples,
            loss=loss,
            accuracy=accuracy,
            training_time=training_time,
            timestamp=time.time()
        )

    def _load_weights(self, weights: dict[str, torch.Tensor]) -> None:
        """Load weights into local model"""
        self.global_weights = {name: param.clone() for name, param in self.local_model.named_parameters()}
        with torch.no_grad():
            for name, param in self.local_model.named_parameters():
                if name in weights:
                    param.data.copy_(weights[name].to(self.device))


class FederatedLearningManager:
    """
    High-level manager for federated learning in the distributed AI network.
    """

    def __init__(self,
                 network: "P2PNetwork",
                 model: nn.Module,
                 config: FederatedConfig | None = None):

        self.network = network
        self.config = config or FederatedConfig()
        self.server = FederatedServer(model, config)
        self.client: FederatedClient | None = None
        self.is_coordinator = False
        self.running = False

    def set_as_coordinator(self, model: nn.Module, device: str = "auto") -> None:
        """Set this node as the federated learning coordinator"""
        self.is_coordinator = True
        self.server = FederatedServer(model, self.config, device)

    def set_as_client(self, model: nn.Module, train_loader: DataLoader[Any], device: str = "auto") -> None:
        """Set this node as a federated learning client"""
        self.is_coordinator = False
        self.client = FederatedClient(self.network.node_id, model, train_loader, self.config, device)

    async def start(self) -> None:
        """Start federated learning"""
        self.running = True

        if self.is_coordinator:
            # Register callback for round completion
            self.server.on_round_complete = self._on_round_complete

            # Start training rounds
            asyncio.create_task(self._run_training_loop())
        else:
            # Register as client
            await self._register_as_client()

    async def _run_training_loop(self) -> None:
        """Main training loop for coordinator"""
        while self.running and self.server.current_round < self.config.num_rounds:
            try:
                round_result = await self.server.start_round()
                logger.info(f"Round {round_result.round_num} complete: "
                            f"loss={round_result.global_loss:.4f}, "
                            f"acc={round_result.global_accuracy:.4f}")

                # Broadcast updated model to all nodes
                await self._broadcast_model_update()

                # Wait before next round
                await asyncio.sleep(10)

            except Exception as e:
                logger.error(f"Training round failed: {e}")
                await asyncio.sleep(30)

    async def _register_as_client(self) -> None:
        """Register this node as a federated learning client"""
        # Send registration to coordinator
        await self.network.broadcast("fl_register", {
            "client_id": self.network.node_id,
            "capabilities": {
                "compute": True,
                "storage": True
            }
        })

    async def _broadcast_model_update(self) -> None:
        """Broadcast updated global model to all nodes"""
        global_weights = self.server._get_model_weights()
        await self.network.broadcast("fl_model_update", {
            "round": self.server.current_round,
            "weights": {k: v.cpu().numpy().tolist() for k, v in global_weights.items()}
        })

    async def _on_round_complete(self, round_result: FederatedRound) -> None:
        """Callback when round completes"""
        logger.info(f"Federated round {round_result.round_num} completed")
        # Could save checkpoint, update metrics, etc.


# Federated Learning Algorithms Implementation
class FedAvg:
    """Federated Averaging algorithm"""

    @staticmethod
    def aggregate(updates: list[ClientUpdate], global_weights: dict[str, torch.Tensor]) -> dict[str, torch.Tensor]:
        """Standard FedAvg aggregation"""
        total_samples = sum(u.num_samples for u in updates)
        if total_samples == 0:
            return global_weights

        aggregated = {}
        for name in global_weights:
            aggregated[name] = torch.zeros_like(global_weights[name])

            for update in updates:
                weight = update.num_samples / total_samples
                if name in update.model_delta:
                    aggregated[name] += update.model_delta[name] * weight

        # Apply to global weights
        result = {}
        for name in global_weights:
            if name in aggregated:
                result[name] = global_weights[name] + aggregated[name]
            else:
                result[name] = global_weights[name]

        return result


class FedProx:
    """Federated Proximal algorithm"""

    @staticmethod
    def aggregate(updates: list[ClientUpdate], global_weights: dict[str, torch.Tensor], mu: float = 0.01) -> dict[str, torch.Tensor]:  # noqa: E501
        """FedProx aggregation with proximal term"""
        # Similar to FedAvg but with proximal regularization during local training
        # The aggregation is the same as FedAvg
        return FedAvg.aggregate(updates, global_weights)

    @staticmethod
    def proximal_term(local_weights: dict[str, torch.Tensor], global_weights: dict[str, torch.Tensor], mu: float) -> float:  # noqa: E501
        """Compute proximal regularization term"""
        proximal: Any = 0
        for name in global_weights:
            if name in local_weights:
                diff = local_weights[name] - global_weights[name]
                proximal += (diff ** 2).sum()
        return float((mu / 2) * proximal)


class SCAFFOLD:
    """SCAFFOLD algorithm for client drift correction"""

    def __init__(self) -> None:
        self.server_control_variates: dict[str, torch.Tensor] = {}
        self.client_control_variates: dict[str, dict[str, torch.Tensor]] = {}

    def update_server_control(self, client_updates: list[ClientUpdate], lr: float) -> None:
        """Update server control variates"""
        for update in client_updates:
            for name, delta in update.model_delta.items():
                if name not in self.server_control_variates:
                    self.server_control_variates[name] = torch.zeros_like(delta)

                # c = c + (1/n) * delta
                self.server_control_variates[name] += delta / len(client_updates)

    def get_client_control(self, client_id: str) -> dict[str, torch.Tensor]:
        """Get control variates for client"""
        return self.client_control_variates.get(client_id, {})

    def update_client_control(self, client_id: str, local_update: dict[str, torch.Tensor]) -> None:
        """Update client control variates"""
        if client_id not in self.client_control_variates:
            self.client_control_variates[client_id] = {}

        for name, delta in local_update.items():
            if name in self.client_control_variates[client_id]:
                self.client_control_variates[client_id][name] += delta
            else:
                self.client_control_variates[client_id][name] = delta.clone()


# Utility functions
def compute_model_similarity(weights1: dict[str, torch.Tensor], weights2: dict[str, torch.Tensor]) -> float:
    """Compute cosine similarity between two model weight sets"""
    similarities = []
    for name in weights1:
        if name in weights2:
            w1 = weights1[name].flatten()
            w2 = weights2[name].flatten()
            cos_sim = F.cosine_similarity(w1.unsqueeze(0), w2.unsqueeze(0))
            similarities.append(cos_sim.item())
    return sum(similarities) / len(similarities) if similarities else 0.0


def compute_gradient_diversity(updates: list[ClientUpdate]) -> float:
    """Compute gradient diversity metric"""
    if len(updates) < 2:
        return 1.0

    diversities = []
    for i in range(len(updates)):
        for j in range(i + 1, len(updates)):
            count = 0
            for name in updates[i].model_delta:
                if name in updates[j].model_delta:
                    g1 = updates[i].model_delta[name].flatten()
                    g2 = updates[j].model_delta[name].flatten()
                    cos_sim = F.cosine_similarity(g1.unsqueeze(0), g2.unsqueeze(0))
                    diversities.append(1 - cos_sim.item())
                    count += 1

    return sum(diversities) / len(diversities) if diversities else 0.0


def save_federated_checkpoint(server: FederatedServer, path: str) -> None:
    """Save federated learning checkpoint"""
    checkpoint = {
        "round": server.current_round,
        "global_weights": {k: v.cpu() for k, v in server._get_model_weights().items()},
        "config": asdict(server.config),
        "round_history": [
            {
                "round_num": r.round_num,
                "global_loss": r.global_loss,
                "global_accuracy": r.global_accuracy,
                "participating_clients": r.participating_clients
            }
            for r in server.round_history
        ],
        "timestamp": time.time()
    }

    torch.save(checkpoint, path)
    logger.info(f"Saved federated checkpoint to {path}")


def load_federated_checkpoint(path: str, model: nn.Module, device: str = "auto") -> FederatedServer:
    """Load federated learning checkpoint"""
    resolved_device = (
        torch.device("cuda" if torch.cuda.is_available() else "cpu")
        if device == "auto" else torch.device(device)
    )
    checkpoint = torch.load(path, map_location=resolved_device)

    config = FederatedConfig(**checkpoint["config"])
    server = FederatedServer(model.to(device), config)
    server.current_round = checkpoint["round"]
    server._set_model_weights(checkpoint["global_weights"])
    server.round_history = checkpoint["round_history"]

    logger.info(f"Loaded federated checkpoint from {path}, round {checkpoint['round']}")
    return server
