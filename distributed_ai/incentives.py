"""
Token-Based Incentive Layer for Distributed AI Network

Implements a token economy for incentivizing compute contribution,
model hosting, and network participation.
"""

import asyncio
import hashlib
import json
import logging
import secrets
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Any, Callable, Set
from collections import defaultdict
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes

logger = logging.getLogger(__name__)


class TransactionType(Enum):
    """Types of transactions in the incentive system"""
    COMPUTE_REWARD = "compute_reward"       # Reward for providing compute
    STORAGE_REWARD = "storage_reward"       # Reward for storing model shards
    BANDWIDTH_REWARD = "bandwidth_reward"   # Reward for relaying traffic
    STAKE = "stake"                         # Stake tokens for validator
    UNSTAKE = "unstake"                     # Unstake tokens
    TRANSFER = "transfer"                   # Transfer tokens between accounts
    SLASH = "slash"                         # Penalty for misbehavior
    MODEL_REGISTRATION = "model_registration"  # Register new model
    GOVERNANCE_VOTE = "governance_vote"     # Vote on governance proposal


@dataclass(slots=True)
class Transaction:
    """Blockchain-style transaction"""
    tx_id: str
    tx_type: TransactionType
    from_address: str
    to_address: str
    amount: int  # In smallest unit (e.g., satoshis)
    fee: int
    nonce: int
    timestamp: float
    payload: Dict = field(default_factory=dict)
    signature: Optional[bytes] = None
    public_key: Optional[bytes] = None

    def to_bytes(self) -> bytes:
        """Serialize transaction for signing"""
        data = {
            "tx_id": self.tx_id,
            "tx_type": self.tx_type.value,
            "from_address": self.from_address,
            "to_address": self.to_address,
            "amount": self.amount,
            "fee": self.fee,
            "nonce": self.nonce,
            "timestamp": self.timestamp,
            "payload": self.payload
        }
        return json.dumps(data, sort_keys=True).encode()

    def verify_signature(self) -> bool:
        """Verify transaction signature"""
        if not self.signature or not self.public_key:
            return False
        try:
            public_key = ed25519.Ed25519PublicKey.from_public_bytes(self.public_key)
            public_key.verify(self.signature, self.to_bytes())
            return True
        except Exception:
            return False


@dataclass(slots=True)
class Block:
    """Block in the incentive blockchain"""
    block_id: str
    height: int
    previous_hash: str
    timestamp: float
    transactions: List[Transaction]
    validator: str
    signature: Optional[bytes] = None
    merkle_root: str = ""

    def compute_hash(self) -> str:
        """Compute block hash"""
        data = {
            "block_id": self.block_id,
            "height": self.height,
            "previous_hash": self.previous_hash,
            "timestamp": self.timestamp,
            "merkle_root": self.merkle_root,
            "validator": self.validator
        }
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

    def compute_merkle_root(self) -> str:
        """Compute Merkle root of transactions"""
        tx_hashes = [hashlib.sha256(tx.to_bytes()).hexdigest() for tx in self.transactions]
        if not tx_hashes:
            return hashlib.sha256(b"empty").hexdigest()

        while len(tx_hashes) > 1:
            next_level = []
            for i in range(0, len(tx_hashes), 2):
                left = tx_hashes[i]
                right = tx_hashes[i + 1] if i + 1 < len(tx_hashes) else left
                combined = hashlib.sha256((left + right).encode()).hexdigest()
                next_level.append(combined)
            tx_hashes = next_level
        return tx_hashes[0]


@dataclass(slots=True)
class Account:
    """User account with token balance"""
    address: str
    public_key: bytes
    balance: int = 0
    stake: int = 0
    nonce: int = 0
    reputation: float = 1.0
    created_at: float = field(default_factory=time.time)
    last_active: float = field(default_factory=time.time)

    def can_spend(self, amount: int) -> bool:
        """Check if account can spend amount"""
        return self.balance >= amount

    def can_stake(self, amount: int) -> bool:
        """Check if account can stake amount"""
        return self.balance >= amount


class TokenEconomy:
    """
    Token economy for the distributed AI network.
    Manages accounts, transactions, and consensus.
    """

    def __init__(self, 
                 initial_supply: int = 100_000_000_000,  # 100B tokens
                 block_reward: int = 1000,
                 block_time: float = 10.0,  # seconds
                 stake_threshold: int = 1_000_000,
                 slash_percentage: float = 0.1):
        
        self.initial_supply = initial_supply
        self.block_reward = block_reward
        self.block_time = block_time
        self.stake_threshold = stake_threshold
        self.slash_percentage = slash_percentage

        # State
        self.accounts: Dict[str, Account] = {}
        self.pending_transactions: List[Transaction] = []
        self.blocks: List[Block] = []
        self.validators: Set[str] = set()
        self.current_height = 0

        # Genesis
        self.genesis_address = "genesis"
        self._create_genesis()

        # Consensus
        self.current_validator_index = 0
        self.validator_list: List[str] = []

        # Rewards tracking
        self.compute_rewards: Dict[str, int] = defaultdict(int)
        self.storage_rewards: Dict[str, int] = defaultdict(int)
        self.bandwidth_rewards: Dict[str, int] = defaultdict(int)

    def _create_genesis(self):
        """Create genesis block and account"""
        # Genesis account gets initial supply
        genesis_account = Account(
            address=self.genesis_address,
            public_key=b"",  # Genesis has no public key
            balance=self.initial_supply
        )
        self.accounts[self.genesis_address] = genesis_account

        # Genesis block
        genesis_block = Block(
            block_id="genesis",
            height=0,
            previous_hash="0" * 64,
            timestamp=time.time(),
            transactions=[],
            validator=self.genesis_address
        )
        genesis_block.merkle_root = genesis_block.compute_merkle_root()
        self.blocks.append(genesis_block)
        self.current_height = 0

    def create_account(self, public_key: bytes) -> str:
        """Create new account from public key"""
        address = self._public_key_to_address(public_key)
        if address in self.accounts:
            raise ValueError("Account already exists")

        account = Account(
            address=address,
            public_key=public_key
        )
        self.accounts[address] = account
        return address

    def _public_key_to_address(self, public_key: bytes) -> str:
        """Derive address from public key"""
        hash_digest = hashlib.sha256(public_key).digest()
        return "ai" + base64.urlsafe_b64encode(hash_digest[:20]).decode().rstrip("=")

    def get_balance(self, address: str) -> int:
        """Get account balance"""
        account = self.accounts.get(address)
        return account.balance if account else 0

    def get_stake(self, address: str) -> int:
        """Get account stake"""
        account = self.accounts.get(address)
        return account.stake if account else 0

    def transfer(self, from_address: str, to_address: str, amount: int, fee: int = 0) -> Transaction:
        """Create transfer transaction"""
        from_account = self.accounts.get(from_address)
        to_account = self.accounts.get(to_address)

        if not from_account:
            raise ValueError(f"From account not found: {from_address}")
        if not to_account:
            raise ValueError(f"To account not found: {to_address}")
        if not from_account.can_spend(amount + fee):
            raise ValueError("Insufficient balance")

        tx = Transaction(
            tx_id=hashlib.sha256(f"{from_address}{to_address}{amount}{time.time()}".encode()).hexdigest()[:16],
            tx_type=TransactionType.TRANSFER,
            from_address=from_address,
            to_address=to_address,
            amount=amount,
            fee=fee,
            nonce=from_account.nonce,
            timestamp=time.time()
        )

        # Update balances (pending)
        from_account.balance -= (amount + fee)
        from_account.nonce += 1
        to_account.balance += amount

        return tx

    def stake(self, address: str, amount: int) -> Transaction:
        """Stake tokens to become validator"""
        account = self.accounts.get(address)
        if not account:
            raise ValueError(f"Account not found: {address}")
        if not account.can_stake(amount):
            raise ValueError("Insufficient balance for stake")
        if amount < self.stake_threshold:
            raise ValueError(f"Minimum stake is {self.stake_threshold}")

        tx = Transaction(
            tx_id=hashlib.sha256(f"stake{address}{amount}{time.time()}".encode()).hexdigest()[:16],
            tx_type=TransactionType.STAKE,
            from_address=address,
            to_address=address,  # Self
            amount=amount,
            fee=0,
            nonce=self.accounts[address].nonce,
            timestamp=time.time()
        )

        account.balance -= amount
        account.stake += amount
        account.nonce += 1

        # Add to validators if stake meets threshold
        if account.stake >= self.stake_threshold:
            self.validators.add(address)
            self._update_validator_list()

        return tx

    def unstake(self, address: str, amount: int) -> Transaction:
        """Unstake tokens"""
        account = self.accounts.get(address)
        if not account:
            raise ValueError(f"Account not found: {address}")
        if account.stake < amount:
            raise ValueError("Insufficient stake")

        tx = Transaction(
            tx_id=hashlib.sha256(f"unstake{address}{amount}{time.time()}".encode()).hexdigest()[:16],
            tx_type=TransactionType.UNSTAKE,
            from_address=address,
            to_address=address,
            amount=amount,
            fee=0,
            nonce=account.nonce,
            timestamp=time.time()
        )

        account.stake -= amount
        account.balance += amount
        account.nonce += 1

        # Remove from validators if stake drops below threshold
        if account.stake < self.stake_threshold:
            self.validators.discard(address)
            self._update_validator_list()

        return tx

    def reward_compute(self, address: str, compute_units: int, model_id: str) -> Transaction:
        """Reward for providing compute"""
        reward = compute_units * self.block_reward

        tx = Transaction(
            tx_id=hashlib.sha256(f"compute{address}{compute_units}{time.time()}".encode()).hexdigest()[:16],
            tx_type=TransactionType.COMPUTE_REWARD,
            from_address=self.genesis_address,
            to_address=address,
            amount=reward,
            fee=0,
            nonce=self.accounts[self.genesis_address].nonce,
            timestamp=time.time(),
            payload={"model_id": model_id, "compute_units": compute_units}
        )

        self.accounts[address].balance += reward
        self.compute_rewards[address] += reward
        self.accounts[self.genesis_address].nonce += 1

        return tx

    def reward_storage(self, address: str, shard_size_mb: int, duration_hours: float) -> Transaction:
        """Reward for storing model shards"""
        # Reward proportional to storage size and duration
        reward = int(shard_size_mb * duration_hours * 10)  # 10 tokens per MB-hour

        tx = Transaction(
            tx_id=hashlib.sha256(f"storage{address}{shard_size_mb}{time.time()}".encode()).hexdigest()[:16],
            tx_type=TransactionType.STORAGE_REWARD,
            from_address=self.genesis_address,
            to_address=address,
            amount=reward,
            fee=0,
            nonce=self.accounts[self.genesis_address].nonce,
            timestamp=time.time()
        )

        self.accounts[address].balance += reward
        self.storage_rewards[address] += reward
        self.accounts[self.genesis_address].nonce += 1

        return tx

    def reward_bandwidth(self, address: str, bytes_transferred: int) -> Transaction:
        """Reward for relaying bandwidth"""
        # 1 token per MB transferred
        reward = bytes_transferred // (1024 * 1024)

        tx = Transaction(
            tx_id=hashlib.sha256(f"bandwidth{address}{bytes_transferred}{time.time()}".encode()).hexdigest()[:16],
            tx_type=TransactionType.BANDWIDTH_REWARD,
            from_address=self.genesis_address,
            to_address=address,
            amount=reward,
            fee=0,
            nonce=self.accounts[self.genesis_address].nonce,
            timestamp=time.time()
        )

        self.accounts[address].balance += reward
        self.bandwidth_rewards[address] += reward
        self.accounts[self.genesis_address].nonce += 1

        return tx

    def slash(self, address: str, reason: str, percentage: float = None) -> Transaction:
        """Slash stake for misbehavior"""
        account = self.accounts.get(address)
        if not account:
            raise ValueError(f"Account not found: {address}")

        slash_pct = percentage or self.slash_percentage
        slash_amount = int(account.stake * slash_pct)

        tx = Transaction(
            tx_id=hashlib.sha256(f"slash{address}{slash_amount}{time.time()}".encode()).hexdigest()[:16],
            tx_type=TransactionType.SLASH,
            from_address=address,
            to_address=self.genesis_address,  # Burned
            amount=slash_amount,
            fee=0,
            nonce=account.nonce,
            timestamp=time.time(),
            payload={"reason": reason, "percentage": slash_pct}
        )

        account.stake -= slash_amount
        account.nonce += 1

        # Remove from validators if stake drops below threshold
        if account.stake < self.stake_threshold:
            self.validators.discard(address)
            self._update_validator_list()

        return tx

    def _update_validator_list(self):
        """Update sorted validator list"""
        self.validator_list = sorted(
            self.validators,
            key=lambda v: self.accounts[v].stake,
            reverse=True
        )

    def select_validator(self) -> Optional[str]:
        """Select next validator using round-robin with stake weighting"""
        if not self.validator_list:
            return None

        # Weighted round-robin based on stake
        total_stake = sum(self.accounts[v].stake for v in self.validator_list)
        if total_stake == 0:
            return None

        # Simple weighted selection
        r = secrets.randbelow(total_stake)
        cumulative = 0
        for validator in self.validator_list:
            cumulative += self.accounts[validator].stake
            if r < cumulative:
                return validator

        return self.validator_list[0] if self.validator_list else None

    def create_block(self, transactions: List[Transaction]) -> Block:
        """Create new block"""
        validator = self.select_validator()
        if not validator:
            raise ValueError("No validators available")

        previous_block = self.blocks[-1]
        
        block = Block(
            block_id=hashlib.sha256(f"{self.current_height + 1}{time.time()}".encode()).hexdigest()[:16],
            height=self.current_height + 1,
            previous_hash=previous_block.compute_hash(),
            timestamp=time.time(),
            transactions=transactions,
            validator=validator
        )

        block.merkle_root = block.compute_merkle_root()
        
        # Sign block (simplified)
        # In production, validator would sign with their private key
        
        self.blocks.append(block)
        self.current_height += 1
        
        # Distribute block reward
        self.accounts[validator].balance += self.block_reward
        
        return block


class IncentiveManager:
    """
    High-level manager for integrating incentives with the distributed AI network.
    """

    def __init__(self, token_economy: TokenEconomy, network: "P2PNetwork"):
        self.token_economy = token_economy
        self.network = network
        self.node_address: Optional[str] = None
        self.node_private_key: Optional[bytes] = None
        self.reward_timers: Dict[str, asyncio.Task] = {}

    def initialize_node(self, private_key: bytes = None):
        """Initialize node identity"""
        if private_key:
            self.node_private_key = private_key
            public_key = private_key.public_key().public_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PublicFormat.Raw
            )
        else:
            # Generate new keypair
            private_key = ed25519.Ed25519PrivateKey.generate()
            self.node_private_key = private_key
            public_key = private_key.public_key().public_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PublicFormat.Raw
            )

        self.node_address = self.token_economy._public_key_to_address(public_key)
        
        # Create account if not exists
        if self.node_address not in self.token_economy.accounts:
            self.token_economy.create_account(public_key)

        logger.info(f"Node initialized: {self.node_address}")

    async def start_reward_tracking(self):
        """Start periodic reward distribution"""
        self.reward_timers["compute"] = asyncio.create_task(self._periodic_compute_rewards())
        self.reward_timers["storage"] = asyncio.create_task(self._periodic_storage_rewards())
        self.reward_timers["bandwidth"] = asyncio.create_task(self._periodic_bandwidth_rewards())

    async def stop_reward_tracking(self):
        """Stop reward tracking"""
        for task in self.reward_timers.values():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _periodic_compute_rewards(self):
        """Periodically reward compute contributions"""
        while True:
            await asyncio.sleep(300)  # Every 5 minutes
            # This would be called by coordinator after successful inference
            pass

    async def _periodic_storage_rewards(self):
        """Periodically reward storage"""
        while True:
            await asyncio.sleep(3600)  # Every hour
            # Reward nodes for storing shards
            pass

    async def _periodic_bandwidth_rewards(self):
        """Periodically reward bandwidth relay"""
        while True:
            await asyncio.sleep(300)  # Every 5 minutes
            # Reward for relaying traffic
            pass

    def record_compute(self, model_id: str, compute_units: int):
        """Record compute contribution for reward"""
        if self.node_address:
            self.token_economy.reward_compute(self.node_address, compute_units, model_id)

    def record_storage(self, shard_size_mb: int, duration_hours: float):
        """Record storage contribution for reward"""
        if self.node_address:
            self.token_economy.reward_storage(self.node_address, shard_size_mb, duration_hours)

    def record_bandwidth(self, bytes_transferred: int):
        """Record bandwidth relay for reward"""
        if self.node_address:
            self.token_economy.reward_bandwidth(self.node_address, bytes_transferred)

    def stake_to_validate(self, amount: int):
        """Stake tokens to become validator"""
        if self.node_address:
            return self.token_economy.stake(self.node_address, amount)

    def unstake(self, amount: int):
        """Unstake tokens"""
        if self.node_address:
            return self.token_economy.unstake(self.node_address, amount)

    def get_balance(self) -> int:
        """Get node balance"""
        if self.node_address:
            return self.token_economy.get_balance(self.node_address)
        return 0

    def get_stake(self) -> int:
        """Get node stake"""
        if self.node_address:
            return self.token_economy.get_stake(self.node_address)
        return 0

    def is_validator(self) -> bool:
        """Check if node is validator"""
        return self.node_address in self.token_economy.validators if self.node_address else False


# Utility functions
def generate_keypair() -> Tuple[ed25519.Ed25519PrivateKey, bytes]:
    """Generate Ed25519 keypair"""
    private_key = ed25519.Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw
    )
    return private_key, public_key


def sign_transaction(tx: Transaction, private_key: ed25519.Ed25519PrivateKey) -> bytes:
    """Sign transaction with private key"""
    return private_key.sign(tx.to_bytes())


def verify_transaction(tx: Transaction) -> bool:
    """Verify transaction signature"""
    return tx.verify_signature()


import base64
import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any, Callable, Set, Tuple
from collections import defaultdict
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes