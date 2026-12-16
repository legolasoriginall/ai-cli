"""Tests for distributed_ai/encryption module."""
import tempfile

import pytest

try:
    pytest.importorskip("cryptography", reason="encryption tests need cryptography (absent in CI lite env)")
except ImportError:
    pytest.skip("cryptography is present but unusable in this environment", allow_module_level=True)

from cryptography.exceptions import InvalidTag

from distributed_ai.encryption import (
    EncryptedData,
    KeyManager,
    ModelEncryptor,
    generate_secure_token,
    hash_password,
    verify_password,
)


class TestKeyManager:
    def setup_method(self) -> None:
        self.tmpdir = tempfile.mkdtemp()
        self.km = KeyManager(key_dir=self.tmpdir)

    def test_generate_symmetric_key(self) -> None:
        key = self.km.generate_symmetric_key("test-sym")
        assert key.key_id == "test-sym"
        assert key.algorithm == "AES-256-GCM"
        assert key.private_key is not None
        assert len(key.private_key) == 32  # AES-256 key

    def test_generate_x25519_keypair(self) -> None:
        key = self.km.generate_x25519_keypair("test-x25519")
        assert key.key_id == "test-x25519"
        assert key.algorithm == "X25519"
        assert key.private_key is not None
        assert len(key.private_key) == 32
        assert key.public_key is not None
        assert len(key.public_key) == 32

    def test_get_key(self) -> None:
        self.km.generate_symmetric_key("test-get")
        retrieved = self.km.get_key("test-get")
        assert retrieved is not None
        assert retrieved.key_id == "test-get"

    def test_get_nonexistent_key(self) -> None:
        assert self.km.get_key("nonexistent") is None

    def test_key_persistence(self) -> None:
        """Keys should persist across KeyManager instances."""
        key = self.km.generate_symmetric_key("test-persist")
        km2 = KeyManager(key_dir=self.tmpdir)
        retrieved = km2.get_key("test-persist")
        assert retrieved is not None
        assert retrieved.key_id == "test-persist"
        # Keys are saved as base64-encoded strings, decode for comparison
        import base64
        from typing import cast
        assert base64.b64decode(cast(bytes, retrieved.private_key)) == key.private_key


class TestModelEncryptor:
    def setup_method(self) -> None:
        self.tmpdir = tempfile.mkdtemp()
        self.km = KeyManager(key_dir=self.tmpdir)
        self.me = ModelEncryptor(self.km)
        self.key = self.km.generate_symmetric_key("test-encrypt")

    def test_encrypt_decrypt_weights(self) -> None:
        weights = {"layer1.weight": [0.1, 0.2, 0.3], "layer1.bias": [0.5]}
        encrypted = self.me.encrypt_model_weights(weights, "test-encrypt")
        assert encrypted.ciphertext is not None
        assert encrypted.nonce is not None
        assert encrypted.key_id == "test-encrypt"
        assert encrypted.algorithm == "AES-256-GCM"

        decrypted = self.me.decrypt_model_weights(encrypted)
        assert decrypted == weights

    def test_decrypt_wrong_key_raises_invalid_tag(self) -> None:
        weights = {"layer1.weight": [0.1]}
        encrypted = self.me.encrypt_model_weights(weights, "test-encrypt")

        # Create another key
        self.km.generate_symmetric_key("other-key")
        with pytest.raises(InvalidTag):
            self.me.decrypt_model_weights(
                EncryptedData(
                    ciphertext=encrypted.ciphertext,
                    nonce=encrypted.nonce,
                    key_id="other-key",
                    algorithm="AES-256-GCM",
                )
            )

    def test_encrypt_missing_key_raises(self) -> None:
        with pytest.raises(ValueError):
            self.me.encrypt_model_weights({"a": [1]}, "nonexistent-key")

    def test_decrypt_missing_key_raises(self) -> None:
        with pytest.raises(ValueError):
            self.me.decrypt_model_weights(
                EncryptedData(
                    ciphertext=b"",
                    nonce=b"\x00" * 12,
                    key_id="nonexistent-key",
                    algorithm="AES-256-GCM",
                )
            )


class TestPasswordHashing:
    def test_hash_and_verify(self) -> None:
        hashed, salt = hash_password("mypassword")
        assert verify_password("mypassword", hashed, salt) is True
        assert verify_password("wrongpassword", hashed, salt) is False

    def test_generate_secure_token(self) -> None:
        token = generate_secure_token()
        assert len(token) > 0
        token2 = generate_secure_token()
        assert token != token2  # Should be random
