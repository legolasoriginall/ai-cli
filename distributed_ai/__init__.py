"""
Distributed AI Network - Tor-like P2P AI Inference Network

A decentralized AI inference network that:
- Runs without central servers
- Distributes model shards across nodes
- Coordinates inference via P2P
- Accessible via web UI
- Works on consumer hardware
"""

from .network import P2PNetwork, NodeRole, NodeInfo, ModelShard
from .sharding import ModelSharder, ModelRegistry
from .coordinator import InferenceCoordinator, InferenceRequest, InferenceResponse
from .inference import (
    ShardInferenceEngine,
    ModelManager,
    ShardConfig,
    InferenceResult,
    PipelineParallelModel,
)
from .encryption import (
    KeyManager,
    ModelEncryptor,
    SecureInferenceChannel,
    EncryptedModelStore,
    EncryptionKey,
    EncryptedData,
    generate_secure_token,
    hash_password,
    verify_password,
)
from .incentives import (
    TokenEconomy,
    IncentiveManager,
    Transaction,
    TransactionType,
    Block,
    Account,
    generate_keypair,
    sign_transaction,
    verify_transaction,
)
from .federated import (
    FederatedServer,
    FederatedClient,
    FederatedLearningManager,
    FederatedConfig,
    FederatedAlgorithm,
    AggregationStrategy,
    ClientUpdate,
    FederatedRound,
    FedAvg,
    FedProx,
    SCAFFOLD,
    compute_model_similarity,
    compute_gradient_diversity,
    save_federated_checkpoint,
    load_federated_checkpoint,
)
from .encryption import (
    KeyManager,
    ModelEncryptor,
    SecureInferenceChannel,
    EncryptedModelStore,
    EncryptionKey,
    EncryptedData,
    generate_secure_token,
    hash_password,
    verify_password,
)
from .incentives import (
    TokenEconomy,
    IncentiveManager,
    Transaction,
    TransactionType,
    Block,
    Account,
    generate_keypair,
    sign_transaction,
    verify_transaction,
)
from .marketplace import (
    ModelCategory,
    ModelFormat,
    LicenseType,
    ModelMetadata,
    ModelReview,
    PurchaseRecord,
    ModelSubscription,
    ModelMarketplace,
    MarketplaceSmartContract,
    MarketplaceAPI,
)
from .webrtc import WebRTCSignalingServer, WebRTCSignal, WebRTCPeer, SignalingMessageType
from .pwa import PWAConfig, PWAManager, PWAServer, generate_pwa_html
from .web_ui import WebUI
from .node import DistributedAI

__version__ = "0.1.0"
__all__ = [
    "P2PNetwork",
    "NodeRole",
    "NodeInfo",
    "ModelShard",
    "ModelSharder",
    "ModelRegistry",
    "InferenceCoordinator",
    "InferenceRequest",
    "InferenceResponse",
    "ShardInferenceEngine",
    "ModelManager",
    "ShardConfig",
    "InferenceResult",
    "PipelineParallelModel",
    "KeyManager",
    "ModelEncryptor",
    "SecureInferenceChannel",
    "EncryptedModelStore",
    "EncryptionKey",
    "EncryptedData",
    "generate_secure_token",
    "hash_password",
    "verify_password",
    "TokenEconomy",
    "IncentiveManager",
    "Transaction",
    "TransactionType",
    "Block",
    "Account",
    "generate_keypair",
    "sign_transaction",
    "verify_transaction",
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
    "WebRTCSignalingServer",
    "WebRTCSignal",
    "WebRTCPeer",
    "SignalingMessageType",
    "PWAConfig",
    "PWAManager",
    "PWAServer",
    "generate_pwa_html",
    "FederatedServer",
    "FederatedClient",
    "FederatedLearningManager",
    "FederatedConfig",
    "FederatedAlgorithm",
    "AggregationStrategy",
    "ClientUpdate",
    "FederatedRound",
    "FedAvg",
    "FedProx",
    "SCAFFOLD",
    "compute_model_similarity",
    "compute_gradient_diversity",
    "save_federated_checkpoint",
    "load_federated_checkpoint",
    "WebUI",
    "DistributedAI",
]