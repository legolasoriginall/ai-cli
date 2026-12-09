"""
Model Encryption for Privacy-Preserving Distributed AI

Provides encryption/decryption of model weights and inference data
to ensure privacy in the distributed network.
"""

import os
import json
import base64
import hashlib
import secrets
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any, Tuple
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
import logging

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class EncryptionKey:
    """Encryption key with metadata"""
    key_id: str
    algorithm: str  # "AES-256-GCM", "X25519", "RSA-OAEP"
    public_key: Optional[bytes] = None
    private_key: Optional[bytes] = None
    created_at: float = field(default_factory=lambda: __import__('time').time())
    expires_at: Optional[float] = None
    metadata: Dict = field(default_factory=dict)


@dataclass(slots=True)
class EncryptedData:
    """Encrypted data container"""
    ciphertext: bytes
    nonce: bytes
    key_id: str
    algorithm: str
    associated_data: Optional[bytes] = None
    tag: Optional[bytes] = None  # For AES-GCM


class KeyManager:
    """
    Manages encryption keys for model encryption.
    Supports symmetric (AES-GCM) and asymmetric (X25519, RSA) encryption.
    """

    def __init__(self, key_dir: str = "./keys"):
        self.key_dir = Path(key_dir)
        self.key_dir.mkdir(parents=True, exist_ok=True)
        self.keys: Dict[str, EncryptionKey] = {}
        self._load_keys()

    def _load_keys(self):
        """Load keys from disk"""
        for key_file in self.key_dir.glob("*.key"):
            try:
                with open(key_file, "r") as f:
                    data = json.load(f)
                key = EncryptionKey(**data)
                self.keys[key.key_id] = key
            except Exception as e:
                logger.warning(f"Failed to load key {key_file}: {e}")

    def _save_key(self, key: EncryptionKey):
        """Save key to disk"""
        key_file = self.key_dir / f"{key.key_id}.key"
        with open(key_file, "w") as f:
            json.dump({
                "key_id": key.key_id,
                "algorithm": key.algorithm,
                "public_key": base64.b64encode(key.public_key).decode() if key.public_key else None,
                "private_key": base64.b64encode(key.private_key).decode() if key.private_key else None,
                "created_at": key.created_at,
                "expires_at": key.expires_at,
                "metadata": key.metadata
            }, f, indent=2)
        os.chmod(key_file, 0o600)  # Restrict permissions

    def generate_symmetric_key(self, key_id: str = None) -> EncryptionKey:
        """Generate a new AES-256-GCM symmetric key"""
        key_id = key_id or f"sym-{secrets.token_hex(16)}"
        key = AESGCM.generate_key(bit_length=256)
        
        enc_key = EncryptionKey(
            key_id=key_id,
            algorithm="AES-256-GCM",
            private_key=key
        )
        self.keys[key_id] = EncryptionKey(
            key_id=key_id,
            algorithm="AES-256-GCM",
            private_key=key
        )
        self._save_key(self.keys[key_id])
        return self.keys[key_id]

    def generate_x25519_keypair(self, key_id: str = None) -> EncryptionKey:
        """Generate X25519 key pair for ECDH"""
        key_id = key_id or f"x25519-{secrets.token_hex(16)}"
        private_key = X25519PrivateKey.generate()
        public_key = private_key.public_key()

        enc_key = EncryptionKey(
            key_id=key_id,
            algorithm="X25519",
            private_key=private_key.private_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PrivateFormat.Raw,
                encryption_algorithm=serialization.NoEncryption()
            ),
            public_key=public_key.public_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PublicFormat.Raw
            )
        )
        self.keys[key_id] = enc_key
        self._save_key(enc_key)
        return enc_key

    def generate_rsa_keypair(self, key_id: str = None, key_size: int = 4096) -> EncryptionKey:
        """Generate RSA key pair"""
        key_id = key_id or f"rsa-{secrets.token_hex(16)}"
        private_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=key_size
        )
        public_key = private_key.public_key()

        enc_key = EncryptionKey(
            key_id=key_id,
            algorithm="RSA-OAEP",
            private_key=private_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption()
            ),
            public_key=public_key.public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo
            )
        )
        self.keys[key_id] = enc_key
        self._save_key(enc_key)
        return enc_key

    def get_key(self, key_id: str) -> Optional[EncryptionKey]:
        """Get key by ID"""
        return self.keys.get(key_id)

    def derive_shared_key(self, private_key: X25519PrivateKey, peer_public_key: X25519PublicKey) -> bytes:
        """Derive shared secret using X25519 ECDH"""
        shared_key = private_key.exchange(peer_public_key)
        # Derive AES key using HKDF
        hkdf = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=None,
            info=b"distributed-ai-shared-key"
        )
        return hkdf.derive(shared_key)


class ModelEncryptor:
    """
    Encrypts/decrypts model weights and inference data.
    """

    def __init__(self, key_manager: KeyManager):
        self.key_manager = key_manager

    def encrypt_model_weights(self, weights: Dict[str, Any], key_id: str) -> EncryptedData:
        """Encrypt model weights using AES-GCM"""
        key_info = self.key_manager.get_key(key_id)
        if not key_info or key_info.algorithm != "AES-256-GCM":
            raise ValueError(f"Invalid or missing AES key: {key_id}")

        aesgcm = AESGCM(key_info.private_key)
        nonce = secrets.token_bytes(12)  # 96-bit nonce for AES-GCM

        # Serialize weights
        import pickle
        plaintext = pickle.dumps(weights)

        # Encrypt
        ciphertext = aesgcm.encrypt(nonce, plaintext, None)

        return EncryptedData(
            ciphertext=ciphertext,
            nonce=nonce,
            key_id=key_id,
            algorithm="AES-256-GCM"
        )

    def decrypt_model_weights(self, encrypted: EncryptedData) -> Dict[str, Any]:
        """Decrypt model weights"""
        key_info = self.key_manager.get_key(encrypted.key_id)
        if not key_info or key_info.algorithm != "AES-256-GCM":
            raise ValueError(f"Invalid or missing AES key: {encrypted.key_id}")

        aesgcm = AESGCM(key_info.private_key)
        plaintext = aesgcm.decrypt(encrypted.nonce, encrypted.ciphertext, None)

        import pickle
        return pickle.loads(plaintext)

    def encrypt_with_public_key(self, data: bytes, key_id: str) -> EncryptedData:
        """Encrypt data using RSA public key"""
        key_info = self.key_manager.get_key(key_id)
        if not key_info or key_info.algorithm != "RSA-OAEP":
            raise ValueError(f"Invalid or missing RSA key: {key_id}")

        public_key = serialization.load_pem_public_key(key_info.public_key)
        
        # Encrypt with RSA-OAEP
        ciphertext = key_info.public_key.encrypt(
            data,
            padding.OAEP(
                mgf=padding.MGF1(algorithm=hashes.SHA256()),
                algorithm=hashes.SHA256(),
                label=None
            )
        )

        return EncryptedData(
            ciphertext=ciphertext,
            nonce=b"",
            key_id=key_id,
            algorithm="RSA-OAEP"
        )

    def decrypt_with_private_key(self, encrypted: EncryptedData) -> bytes:
        """Decrypt data using RSA private key"""
        key_info = self.key_manager.get_key(encrypted.key_id)
        if not key_info or key_info.algorithm != "RSA-OAEP":
            raise ValueError(f"Invalid or missing RSA key: {encrypted.key_id}")

        private_key = serialization.load_pem_private_key(
            key_info.private_key,
            password=None
        )

        plaintext = private_key.decrypt(
            encrypted.ciphertext,
            padding.OAEP(
                mgf=padding.MGF1(algorithm=hashes.SHA256()),
                algorithm=hashes.SHA256(),
                label=None
            )
        )
        return plaintext


class SecureInferenceChannel:
    """
    Provides end-to-end encrypted inference channel between nodes.
    Uses X25519 for key exchange and AES-GCM for data encryption.
    """

    def __init__(self, key_manager: KeyManager, local_key_id: str):
        self.key_manager = key_manager
        self.local_key_id = local_key_id
        self.local_key = key_manager.get_key(local_key_id)
        if not self.local_key or self.local_key.algorithm != "X25519":
            raise ValueError("Local key must be X25519 for secure channel")

        self.peer_public_keys: Dict[str, X25519PublicKey] = {}
        self.shared_keys: Dict[str, bytes] = {}

    def add_peer(self, peer_id: str, peer_public_key_bytes: bytes):
        """Add peer's public key"""
        peer_public_key = X25519PublicKey.from_public_bytes(peer_public_key_bytes)
        self.peer_public_keys[peer_id] = peer_public_key
        
        # Derive shared key
        private_key = X25519PrivateKey.from_private_bytes(
            self.key_manager.keys[self.local_key_id].private_key
        )
        shared_key = self.key_manager.derive_shared_key(private_key, self.peer_public_keys[peer_id])
        self.shared_keys[peer_id] = shared_key

    def encrypt_for_peer(self, peer_id: str, data: bytes) -> EncryptedData:
        """Encrypt data for a specific peer"""
        if peer_id not in self.shared_keys:
            raise ValueError(f"No shared key with peer: {peer_id}")

        shared_key = self.shared_keys[peer_id]
        aesgcm = AESGCM(shared_key)
        nonce = secrets.token_bytes(12)

        # Add peer ID as associated data
        aad = peer_id.encode()

        ciphertext = aesgcm.encrypt(nonce, data, aad)

        return EncryptedData(
            ciphertext=ciphertext,
            nonce=nonce,
            key_id=self.local_key_id,
            algorithm="AES-256-GCM",
            associated_data=aad
        )

    def decrypt_from_peer(self, peer_id: str, encrypted: EncryptedData) -> bytes:
        """Decrypt data from a specific peer"""
        if peer_id not in self.shared_keys:
            raise ValueError(f"No shared key with peer: {peer_id}")

        shared_key = self.shared_keys[peer_id]
        aesgcm = AESGCM(shared_key)

        aad = peer_id.encode() if encrypted.associated_data else None

        return aesgcm.decrypt(encrypted.nonce, encrypted.ciphertext, aad)


class EncryptedModelStore:
    """
    Encrypted model storage with access control.
    """

    def __init__(self, key_manager: KeyManager, storage_dir: str = "./encrypted_models"):
        self.key_manager = key_manager
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.model_encryptor = ModelEncryptor(key_manager)

    def store_model(self, model_id: str, weights: Dict, encryption_key_id: str,
                    access_control: List[str] = None) -> str:
        """Store encrypted model"""
        # Encrypt weights
        encrypted = self.model_encryptor.encrypt_model_weights(weights, encryption_key_id)

        # Create metadata
        metadata = {
            "model_id": model_id,
            "encryption_key_id": encryption_key_id,
            "algorithm": "AES-256-GCM",
            "created_at": time.time(),
            "access_control": access_control or [],
            "size_bytes": len(encrypted.ciphertext)
        }

        # Save encrypted model
        model_file = self.storage_dir / f"{model_id}.enc"
        with open(model_file, "wb") as f:
            f.write(encrypted.nonce + encrypted.ciphertext)

        # Save metadata
        meta_file = self.storage_dir / f"{model_id}.meta"
        with open(meta_file, "w") as f:
            json.dump(metadata, f, indent=2)

        logger.info(f"Stored encrypted model: {model_id}")
        return str(model_file)

    def load_model(self, model_id: str, user_id: str = None) -> Dict:
        """Load and decrypt model"""
        meta_file = self.storage_dir / f"{model_id}.meta"
        if not meta_file.exists():
            raise FileNotFoundError(f"Model not found: {model_id}")

        with open(meta_file, "r") as f:
            metadata = json.load(f)

        # Check access control
        if metadata.get("access_control") and user_id:
            if user_id not in metadata["access_control"]:
                raise PermissionError(f"User {user_id} not authorized for model {model_id}")

        # Load encrypted model
        model_file = self.storage_dir / f"{model_id}.enc"
        with open(model_file, "rb") as f:
            data = f.read()
            nonce = data[:12]
            ciphertext = data[12:]

        # Decrypt
        encrypted = EncryptedData(
            ciphertext=ciphertext,
            nonce=nonce,
            key_id=metadata["encryption_key_id"],
            algorithm=metadata["algorithm"]
        )

        return self.model_encryptor.decrypt_model_weights(encrypted)


# Utility functions
def generate_secure_token(length: int = 32) -> str:
    """Generate a secure random token"""
    return secrets.token_urlsafe(length)


def hash_password(password: str, salt: bytes = None) -> Tuple[str, bytes]:
    """Hash password using PBKDF2"""
    if salt is None:
        salt = secrets.token_bytes(16)
    
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=100000
    )
    key = kdf.derive(password.encode())
    return base64.b64encode(key).decode(), salt


def verify_password(password: str, hashed: str, salt: bytes) -> bool:
    """Verify password against hash"""
    key, _ = hash_password(password, salt)
    return secrets.compare_digest(key, hashed)


import time
import json
import base64
import pickle
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any, Tuple
from pathlib import Path
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM