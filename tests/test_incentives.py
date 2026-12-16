"""Unit tests for distributed_ai.incentives (TokenEconomy + IncentiveManager)."""

import pytest

try:
    pytest.importorskip("cryptography", reason="incentives tests need cryptography (absent in CI lite env)")
except ImportError:
    pytest.skip("cryptography is present but unusable in this environment", allow_module_level=True)

from cryptography.hazmat.primitives.asymmetric import ed25519

from distributed_ai.incentives import (
    Account,
    Block,
    IncentiveManager,
    TokenEconomy,
    Transaction,
    TransactionType,
    generate_keypair,
    sign_transaction,
    verify_transaction,
)


@pytest.fixture()
def economy() -> TokenEconomy:
    # Small numbers keep the arithmetic assertions readable.
    return TokenEconomy(initial_supply=1_000_000, block_reward=100, stake_threshold=1000)


def _account(economy: TokenEconomy, seed: bytes) -> str:
    address = economy.create_account(seed)
    return address


class TestGenesisAndAccounts:
    def test_genesis_state(self, economy: TokenEconomy) -> None:
        assert economy.get_balance("genesis") == 1_000_000
        assert economy.current_height == 0
        assert len(economy.blocks) == 1
        assert economy.blocks[0].block_id == "genesis"
        assert economy.blocks[0].previous_hash == "0" * 64

    def test_create_account_and_duplicate(self, economy: TokenEconomy) -> None:
        address = _account(economy, b"pubkey-alice")
        assert address.startswith("ai")
        assert economy.get_balance(address) == 0
        assert economy.get_balance("aiUnknown") == 0
        assert economy.get_stake("aiUnknown") == 0
        with pytest.raises(ValueError, match="already exists"):
            economy.create_account(b"pubkey-alice")

    def test_account_spend_guards(self) -> None:
        account = Account(address="aiX", public_key=b"k", balance=50)
        assert account.can_spend(50) is True
        assert account.can_spend(51) is False
        assert account.can_stake(50) is True
        assert account.can_stake(51) is False


class TestTransfer:
    def test_transfer_moves_balance_with_fee(self, economy: TokenEconomy) -> None:
        alice = _account(economy, b"pubkey-alice")
        bob = _account(economy, b"pubkey-bob")
        economy.transfer("genesis", alice, 5000)
        tx = economy.transfer(alice, bob, 1000, fee=10)
        assert tx.tx_type is TransactionType.TRANSFER
        assert economy.get_balance(alice) == 3990
        assert economy.get_balance(bob) == 1000

    def test_transfer_validation(self, economy: TokenEconomy) -> None:
        alice = _account(economy, b"pubkey-alice")
        bob = _account(economy, b"pubkey-bob")
        with pytest.raises(ValueError, match="Insufficient balance"):
            economy.transfer(alice, bob, 1)
        with pytest.raises(ValueError, match="not found"):
            economy.transfer("aiGhost", bob, 1)
        with pytest.raises(ValueError, match="not found"):
            economy.transfer(alice, "aiGhost", 1)


class TestStakeUnstakeSlash:
    def test_stake_requires_threshold_and_balance(self, economy: TokenEconomy) -> None:
        alice = _account(economy, b"pubkey-alice")
        economy.transfer("genesis", alice, 5000)
        with pytest.raises(ValueError, match="Minimum stake"):
            economy.stake(alice, 999)
        tx = economy.stake(alice, 1000)
        assert tx.tx_type is TransactionType.STAKE
        assert economy.get_stake(alice) == 1000
        assert economy.get_balance(alice) == 4000
        assert alice in economy.validators

    def test_unstake_and_slash(self, economy: TokenEconomy) -> None:
        alice = _account(economy, b"pubkey-alice")
        economy.transfer("genesis", alice, 5000)
        economy.stake(alice, 2000)
        economy.unstake(alice, 500)
        assert economy.get_stake(alice) == 1500
        assert economy.get_balance(alice) == 3500
        with pytest.raises(ValueError, match="Insufficient stake"):
            economy.unstake(alice, 9999)
        tx = economy.slash(alice, "misbehavior", percentage=0.2)
        assert tx.tx_type is TransactionType.SLASH
        assert economy.get_stake(alice) == 1200
        with pytest.raises(ValueError, match="not found"):
            economy.slash("aiGhost", "x")


class TestRewards:
    def test_compute_reward(self, economy: TokenEconomy) -> None:
        alice = _account(economy, b"pubkey-alice")
        tx = economy.reward_compute(alice, 3, "model-1")
        assert tx.amount == 300  # 3 units * block_reward(100)
        assert economy.get_balance(alice) == 300
        assert economy.compute_rewards[alice] == 300

    def test_storage_reward(self, economy: TokenEconomy) -> None:
        alice = _account(economy, b"pubkey-alice")
        economy.reward_storage(alice, 100, 2.0)
        assert economy.get_balance(alice) == 2000  # 100 MB * 2 h * 10
        assert economy.storage_rewards[alice] == 2000

    def test_bandwidth_reward(self, economy: TokenEconomy) -> None:
        alice = _account(economy, b"pubkey-alice")
        economy.reward_bandwidth(alice, 5 * 1024 * 1024)
        assert economy.get_balance(alice) == 5
        assert economy.bandwidth_rewards[alice] == 5


class TestBlocks:
    def test_create_block_requires_validator(self, economy: TokenEconomy) -> None:
        with pytest.raises(ValueError, match="No validators"):
            economy.create_block([])

    def test_create_block_advances_chain_and_pays_validator(self, economy: TokenEconomy) -> None:
        alice = _account(economy, b"pubkey-alice")
        economy.transfer("genesis", alice, 5000)
        economy.stake(alice, 1000)
        before = economy.get_balance(alice)
        block = economy.create_block([])
        assert block.height == 1
        assert block.validator == alice
        assert block.previous_hash == economy.blocks[0].compute_hash()
        assert block.merkle_root == block.compute_merkle_root()
        assert economy.current_height == 1
        assert economy.get_balance(alice) == before + 100
        assert economy.select_validator() == alice

    def test_block_hash_and_merkle_root(self) -> None:
        tx = Transaction(
            tx_id="tx1",
            tx_type=TransactionType.TRANSFER,
            from_address="aiA",
            to_address="aiB",
            amount=1,
            fee=0,
            nonce=0,
            timestamp=1.0,
        )
        block = Block(
            block_id="b1",
            height=1,
            previous_hash="0" * 64,
            timestamp=2.0,
            transactions=[tx],
            validator="aiA",
        )
        assert block.compute_hash() == block.compute_hash()
        assert len(block.compute_hash()) == 64
        assert block.compute_merkle_root() == block.compute_merkle_root()
        empty = Block(
            block_id="b0",
            height=0,
            previous_hash="0" * 64,
            timestamp=0.0,
            transactions=[],
            validator="aiA",
        )
        assert empty.compute_merkle_root()


class TestSignatures:
    def test_sign_and_verify_transaction(self) -> None:
        private_key, public_key = generate_keypair()
        tx = Transaction(
            tx_id="tx1",
            tx_type=TransactionType.TRANSFER,
            from_address="aiA",
            to_address="aiB",
            amount=10,
            fee=1,
            nonce=0,
            timestamp=1.0,
            public_key=public_key,
        )
        assert tx.verify_signature() is False  # unsigned
        tx.signature = sign_transaction(tx, private_key)
        assert tx.verify_signature() is True
        assert verify_transaction(tx) is True
        tx.amount = 999  # tamper after signing
        assert tx.verify_signature() is False

    def test_keypair_types(self) -> None:
        private_key, public_key = generate_keypair()
        assert isinstance(private_key, ed25519.Ed25519PrivateKey)
        assert len(public_key) == 32


class _FakeNetwork:
    """IncentiveManager only stores the network reference; no I/O is needed."""


class TestIncentiveManager:
    def test_initialize_and_record_rewards(self, economy: TokenEconomy) -> None:
        manager = IncentiveManager(economy, _FakeNetwork())  # type: ignore[arg-type]
        assert manager.get_balance() == 0
        assert manager.is_validator() is False
        assert manager.stake_to_validate(1000) is None  # not initialized yet
        manager.initialize_node()
        assert manager.node_address is not None
        manager.record_compute("model-1", 2)
        assert manager.get_balance() == 200
        manager.record_storage(10, 1.0)
        assert manager.get_balance() == 300
        manager.record_bandwidth(3 * 1024 * 1024)
        assert manager.get_balance() == 303

    def test_stake_to_validate_flow(self, economy: TokenEconomy) -> None:
        manager = IncentiveManager(economy, _FakeNetwork())  # type: ignore[arg-type]
        manager.initialize_node()
        assert manager.node_address is not None
        economy.transfer("genesis", manager.node_address, 5000)
        tx = manager.stake_to_validate(1000)
        assert tx is not None
        assert manager.get_stake() == 1000
        assert manager.is_validator() is True
        unstaked = manager.unstake(1000)
        assert unstaked is not None
        assert manager.get_stake() == 0
        assert manager.is_validator() is False
