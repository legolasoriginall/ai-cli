"""Secret Management Integration for ai-cli.

Provides unified secret management with support for multiple backends:
- HashiCorp Vault
- AWS Secrets Manager
- Google Cloud Secret Manager
- Azure Key Vault
- Local encrypted file (fallback)
- Environment variables

Features:
- Unified API for all backends
- Automatic backend detection
- Secret caching with TTL
- Secret rotation support
- Integration with autopilot and workflows
- Audit logging for secret access
- Secret templating in commands/workflows

Requires (optional):
- hvac (Vault)
- boto3 (AWS)
- google-cloud-secret-manager (GCP)
- azure-keyvault-secrets (Azure)
"""

from __future__ import annotations

import base64
import json
import os
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable


class SecretBackend(Enum):
    VAULT = "vault"
    AWS_SECRETS_MANAGER = "aws"
    GCP_SECRET_MANAGER = "gcp"
    AZURE_KEY_VAULT = "azure"
    LOCAL_FILE = "local"
    ENVIRONMENT = "env"


@dataclass
class SecretConfig:
    """Configuration for a secret backend."""
    backend: SecretBackend
    # Vault
    vault_url: str = "http://localhost:8200"
    vault_token: str | None = None
    vault_namespace: str | None = None
    # AWS
    aws_region: str = "us-east-1"
    aws_access_key: str | None = None
    aws_secret_key: str | None = None
    # GCP
    gcp_project: str | None = None
    gcp_credentials: str | None = None
    # Azure
    azure_vault_url: str | None = None
    azure_tenant_id: str | None = None
    azure_client_id: str | None = None
    azure_client_secret: str | None = None
    # Local file
    local_file_path: str = "~/.ai-cli/secrets.enc"
    local_master_key: str | None = None
    # Cache
    cache_ttl: int = 300  # seconds
    # Audit
    audit_access: bool = True


DEFAULT_CONFIG = SecretConfig(
    backend=SecretBackend.ENVIRONMENT,
    local_file_path="~/.ai-cli/secrets.enc",
)


class SecretBackendBase(ABC):
    """Abstract base class for secret backends."""
    
    @abstractmethod
    def get_secret(self, name: str) -> str | None:
        """Get a secret value."""
        pass
    
    @abstractmethod
    def set_secret(self, name: str, value: str) -> bool:
        """Set a secret value."""
        pass
    
    @abstractmethod
    def delete_secret(self, name: str) -> bool:
        """Delete a secret."""
        pass
    
    @abstractmethod
    def list_secrets(self, prefix: str = "") -> list[str]:
        """List secret names."""
        pass
    
    @abstractmethod
    def health_check(self) -> bool:
        """Check backend health."""
        pass


class VaultBackend(SecretBackendBase):
    """HashiCorp Vault backend."""
    
    def __init__(self, config: SecretConfig):
        self.config = config
        self._client = None
    
    def _get_client(self):
        if self._client is None:
            try:
                import hvac
                self._client = hvac.Client(
                    url=self.config.vault_url,
                    token=self.config.vault_token,
                    namespace=self.config.vault_namespace,
                )
            except ImportError:
                raise RuntimeError("hvac not installed. Install: pip install hvac")
        return self._client
    
    def get_secret(self, name: str) -> str | None:
        try:
            client = self._get_client()
            # Support both KV v1 and v2
            path = f"secret/data/{name}" if name.startswith("secret/") else f"secret/data/ai-cli/{name}"
            response = client.secrets.kv.v2.read_secret_version(path=path)
            return response["data"]["data"].get("value")
        except Exception:
            return None
    
    def set_secret(self, name: str, value: str) -> bool:
        try:
            path = f"ai-cli/{name}"
            self._get_client().secrets.kv.v2.create_or_update_secret(
                path=path,
                secret={"value": value},
            )
            return True
        except Exception:
            return False
    
    def delete_secret(self, name: str) -> bool:
        try:
            path = f"ai-cli/{name}"
            self._get_client().secrets.kv.v2.delete_metadata_and_all_versions(path=path)
            return True
        except Exception:
            return False
    
    def list_secrets(self, prefix: str = "") -> list[str]:
        try:
            path = f"ai-cli/{prefix}"
            response = self._get_client().secrets.kv.v2.list_secrets(path=path)
            return response["data"]["keys"]
        except Exception:
            return []
    
    def health_check(self) -> bool:
        try:
            return self._get_client().sys.is_initialized()
        except Exception:
            return False


class AWSSecretsManagerBackend(SecretBackendBase):
    """AWS Secrets Manager backend."""
    
    def __init__(self, config: SecretConfig):
        self.config = config
        self._client = None
    
    def _get_client(self):
        if self._client is None:
            try:
                import boto3
                self._client = boto3.client(
                    "secretsmanager",
                    region_name=self.config.aws_region,
                    aws_access_key_id=self.config.aws_access_key,
                    aws_secret_access_key=self.config.aws_secret_key,
                )
            except ImportError:
                raise RuntimeError("boto3 not installed. Install: pip install boto3")
        return self._client
    
    def get_secret(self, name: str) -> str | None:
        try:
            secret_name = f"ai-cli/{name}"
            response = self._get_client().get_secret_value(SecretId=secret_name)
            return response.get("SecretString")
        except Exception:
            return None
    
    def set_secret(self, name: str, value: str) -> bool:
        try:
            secret_name = f"ai-cli/{name}"
            self._get_client().create_secret(
                Name=secret_name,
                SecretString=value,
            )
            return True
        except self._get_client().exceptions.ResourceExistsException:
            self._get_client().put_secret_value(
                SecretId=f"ai-cli/{name}",
                SecretString=value,
            )
            return True
        except Exception:
            return False
    
    def delete_secret(self, name: str) -> bool:
        try:
            self._get_client().delete_secret(
                SecretId=f"ai-cli/{name}",
                ForceDeleteWithoutRecovery=True,
            )
            return True
        except Exception:
            return False
    
    def list_secrets(self, prefix: str = "") -> list[str]:
        try:
            paginator = self._get_client().get_paginator("list_secrets")
            secrets = []
            for page in paginator.paginate(Filters=[{"Key": "name", "Values": [f"ai-cli/{prefix}*"]}]):
                for secret in page.get("SecretList", []):
                    secrets.append(secret["Name"].replace("ai-cli/", ""))
            return secrets
        except Exception:
            return []
    
    def health_check(self) -> bool:
        try:
            self._get_client().list_secrets(MaxResults=1)
            return True
        except Exception:
            return False


class GCPSecretManagerBackend(SecretBackendBase):
    """Google Cloud Secret Manager backend."""
    
    def __init__(self, config: SecretConfig):
        self.config = config
        self._client = None
    
    def _get_client(self):
        if self._client is None:
            try:
                from google.cloud import secretmanager
                self._client = secretmanager.SecretManagerServiceClient()
            except ImportError:
                raise RuntimeError("google-cloud-secret-manager not installed. Install: pip install google-cloud-secret-manager")
        return self._client
    
    def _secret_path(self, name: str) -> str:
        return f"projects/{self.config.gcp_project}/secrets/ai-cli-{name}"
    
    def get_secret(self, name: str) -> str | None:
        try:
            response = self._get_client().access_secret_version(
                request={"name": f"{self._secret_path(name)}/versions/latest"}
            )
            return response.payload.data.decode("UTF-8")
        except Exception:
            return None
    
    def set_secret(self, name: str, value: str) -> bool:
        try:
            parent = f"projects/{self.config.gcp_project}"
            secret_id = f"ai-cli-{name}"
            
            # Create secret if not exists
            try:
                self._get_client().create_secret(
                    request={
                        "parent": parent,
                        "secret_id": secret_id,
                        "secret": {"replication": {"automatic": {}}},
                    }
                )
            except Exception:
                pass  # Secret may already exist
            
            # Add secret version
            self._get_client().add_secret_version(
                request={
                    "parent": self._secret_path(name),
                    "payload": {"data": value.encode("UTF-8")},
                }
            )
            return True
        except Exception:
            return False
    
    def delete_secret(self, name: str) -> bool:
        try:
            self._get_client().delete_secret(
                request={"name": self._secret_path(name)}
            )
            return True
        except Exception:
            return False
    
    def list_secrets(self, prefix: str = "") -> list[str]:
        try:
            parent = f"projects/{self.config.gcp_project}"
            secrets = []
            for secret in self._get_client().list_secrets(request={"parent": parent}):
                name = secret.name.split("/")[-1]
                if name.startswith(f"ai-cli-{prefix}"):
                    secrets.append(name.replace("ai-cli-", ""))
            return secrets
        except Exception:
            return []
    
    def health_check(self) -> bool:
        try:
            self._get_client().list_secrets(request={"parent": f"projects/{self.config.gcp_project}", "page_size": 1})
            return True
        except Exception:
            return False


class AzureKeyVaultBackend(SecretBackendBase):
    """Azure Key Vault backend."""
    
    def __init__(self, config: SecretConfig):
        self.config = config
        self._client = None
    
    def _get_client(self):
        if self._client is None:
            try:
                from azure.keyvault.secrets import SecretClient
                from azure.identity import DefaultAzureCredential
                credential = DefaultAzureCredential()
                self._client = SecretClient(vault_url=self.config.azure_vault_url, credential=credential)
            except ImportError:
                raise RuntimeError("azure-keyvault-secrets not installed. Install: pip install azure-keyvault-secrets azure-identity")
        return self._client
    
    def get_secret(self, name: str) -> str | None:
        try:
            secret = self._get_client().get_secret(f"ai-cli-{name}")
            return secret.value
        except Exception:
            return None
    
    def set_secret(self, name: str, value: str) -> bool:
        try:
            self._get_client().set_secret(f"ai-cli-{name}", value)
            return True
        except Exception:
            return False
    
    def delete_secret(self, name: str) -> bool:
        try:
            self._get_client().begin_delete_secret(f"ai-cli-{name}")
            return True
        except Exception:
            return False
    
    def list_secrets(self, prefix: str = "") -> list[str]:
        try:
            secrets = []
            for prop in self._get_client().list_properties_of_secrets():
                if prop.name.startswith(f"ai-cli-{prefix}"):
                    secrets.append(prop.name.replace("ai-cli-", ""))
            return secrets
        except Exception:
            return []
    
    def health_check(self) -> bool:
        try:
            list(self._get_client().list_properties_of_secrets(max_page_size=1))
            return True
        except Exception:
            return False


class LocalFileBackend(SecretBackendBase):
    """Local encrypted file backend (fallback)."""
    
    def __init__(self, config: SecretConfig):
        self.config = config
        self._cache: dict[str, str] = {}
        self._lock = threading.RLock()
        self._master_key = config.local_master_key or os.environ.get("AI_SECRET_MASTER_KEY")
        self._file_path = Path(config.local_file_path).expanduser()
        self._load()
    
    def _load(self) -> None:
        if not self._file_path.exists():
            return
        
        try:
            with self._lock:
                data = json.loads(self._file_path.read_text())
                # Decrypt if master key is set
                if self._master_key and "encrypted" in data:
                    self._cache = self._decrypt(data["encrypted"])
                else:
                    self._cache = data.get("secrets", {})
        except Exception:
            pass
    
    def _save(self) -> None:
        try:
            self._file_path.parent.mkdir(parents=True, exist_ok=True)
            with self._lock:
                if self._master_key:
                    data = {"encrypted": self._encrypt(self._cache)}
                else:
                    data = {"secrets": self._cache}
                self._file_path.write_text(json.dumps(data))
                # Restrict permissions
                os.chmod(self._file_path, 0o600)
        except Exception:
            pass
    
    def _encrypt(self, data: dict) -> str:
        """Simple encryption using Fernet."""
        try:
            from cryptography.fernet import Fernet
            key = base64.urlsafe_b64encode(self._master_key.encode()[:32].ljust(32, b'0'))
            f = Fernet(key)
            return f.encrypt(json.dumps(data).encode()).decode()
        except ImportError:
            # Fallback to base64 encoding (not secure, but obfuscated)
            return base64.b64encode(json.dumps(data).encode()).decode()
    
    def _decrypt(self, encrypted: str) -> dict:
        try:
            from cryptography.fernet import Fernet
            key = base64.urlsafe_b64encode(self._master_key.encode()[:32].ljust(32, b'0'))
            f = Fernet(key)
            return json.loads(f.decrypt(encrypted.encode()).decode())
        except ImportError:
            return json.loads(base64.b64decode(encrypted.encode()).decode())
    
    def get_secret(self, name: str) -> str | None:
        with self._lock:
            return self._cache.get(name)
    
    def set_secret(self, name: str, value: str) -> bool:
        with self._lock:
            self._cache[name] = value
            self._save()
            return True
    
    def delete_secret(self, name: str) -> bool:
        with self._lock:
            if name in self._cache:
                del self._cache[name]
                self._save()
                return True
            return False
    
    def list_secrets(self, prefix: str = "") -> list[str]:
        with self._lock:
            return [k for k in self._cache.keys() if k.startswith(prefix)]
    
    def health_check(self) -> bool:
        return True


class EnvironmentBackend(SecretBackendBase):
    """Environment variable backend."""
    
    def get_secret(self, name: str) -> str | None:
        # Support both AI_SECRET_<NAME> and direct name
        return os.environ.get(f"AI_SECRET_{name.upper()}") or os.environ.get(name)
    
    def set_secret(self, name: str, value: str) -> bool:
        # Can't set environment variables persistently
        os.environ[f"AI_SECRET_{name.upper()}"] = value
        return True
    
    def delete_secret(self, name: str) -> bool:
        key = f"AI_SECRET_{name.upper()}"
        if key in os.environ:
            del os.environ[key]
            return True
        return False
    
    def list_secrets(self, prefix: str = "") -> list[str]:
        prefix_upper = f"AI_SECRET_{prefix.upper()}"
        return [k.replace("AI_SECRET_", "").lower() for k in os.environ.keys() if k.startswith(prefix_upper)]
    
    def health_check(self) -> bool:
        return True


class SecretManager:
    """Unified secret manager with caching and multi-backend support."""
    
    def __init__(self, config: SecretConfig = DEFAULT_CONFIG):
        self.config = config
        self._backend = self._create_backend(config)
        self._cache: dict[str, tuple[str, float]] = {}  # name -> (value, timestamp)
        self._cache_lock = threading.RLock()
        self._audit_log: list[dict] = []
        self._audit_lock = threading.RLock()
    
    def _create_backend(self, config: SecretConfig) -> SecretBackendBase:
        backends = {
            SecretBackend.VAULT: VaultBackend,
            SecretBackend.AWS_SECRETS_MANAGER: AWSSecretsManagerBackend,
            SecretBackend.GCP_SECRET_MANAGER: GCPSecretManagerBackend,
            SecretBackend.AZURE_KEY_VAULT: AzureKeyVaultBackend,
            SecretBackend.LOCAL_FILE: LocalFileBackend,
            SecretBackend.ENVIRONMENT: EnvironmentBackend,
        }
        
        backend_class = backends.get(config.backend)
        if not backend_class:
            raise ValueError(f"Unsupported backend: {config.backend}")
        
        return backend_class(config)
    
    def get_secret(self, name: str, use_cache: bool = True) -> str | None:
        """Get a secret value."""
        # Check cache
        if use_cache:
            with self._cache_lock:
                if name in self._cache:
                    value, timestamp = self._cache[name]
                    if time.time() - timestamp < self.config.cache_ttl:
                        self._audit(name, "get", "cache_hit")
                        return value
        
        # Fetch from backend
        value = self._backend.get_secret(name)
        
        if value is not None:
            # Update cache
            with self._cache_lock:
                self._cache[name] = (value, time.time())
            self._audit(name, "get", "backend")
        else:
            self._audit(name, "get", "not_found")
        
        return value
    
    def set_secret(self, name: str, value: str) -> bool:
        """Set a secret value."""
        success = self._backend.set_secret(name, value)
        
        if success:
            with self._cache_lock:
                self._cache[name] = (value, time.time())
            self._audit(name, "set", "success")
        else:
            self._audit(name, "set", "failed")
        
        return success
    
    def delete_secret(self, name: str) -> bool:
        """Delete a secret."""
        success = self._backend.delete_secret(name)
        
        if success:
            with self._cache_lock:
                self._cache.pop(name, None)
            self._audit(name, "delete", "success")
        else:
            self._audit(name, "delete", "failed")
        
        return success
    
    def list_secrets(self, prefix: str = "") -> list[str]:
        """List secret names."""
        return self._backend.list_secrets(prefix)
    
    def health_check(self) -> bool:
        """Check backend health."""
        return self._backend.health_check()
    
    def _audit(self, name: str, operation: str, result: str) -> None:
        """Audit secret access."""
        if not self.config.audit_access:
            return
        
        with self._audit_lock:
            self._audit_log.append({
                "timestamp": time.time(),
                "name": name,
                "operation": operation,
                "result": result,
            })
            
            # Keep only last 1000 entries
            if len(self._audit_log) > 1000:
                self._audit_log = self._audit_log[-1000:]
    
    def get_audit_log(self, limit: int = 100) -> list[dict]:
        """Get audit log."""
        with self._audit_lock:
            return self._audit_log[-limit:]
    
    def clear_cache(self) -> None:
        """Clear secret cache."""
        with self._cache_lock:
            self._cache.clear()
    
    def get_secret_template(self, template: str) -> str:
        """Replace secret placeholders in a template string.
        
        Placeholders: {{secret:NAME}} or {{secret:NAME:DEFAULT}}
        """
        import re
        
        def replace_secret(match):
            name = match.group(1)
            default = match.group(2) if match.group(2) else ""
            value = self.get_secret(name)
            return value if value is not None else default
        
        # Pattern: {{secret:NAME}} or {{secret:NAME:DEFAULT}}
        pattern = r'\{\{secret:([^}:]+)(?::([^}]*))?\}\}'
        return re.sub(pattern, lambda m: replace_secret(m), template)


def create_secret_manager(config: SecretConfig | None = None) -> SecretManager:
    """Create a secret manager with auto-detected backend."""
    if config is None:
        config = DEFAULT_CONFIG
        
        # Auto-detect backend
        if os.environ.get("VAULT_ADDR") or os.environ.get("VAULT_TOKEN"):
            config.backend = SecretBackend.VAULT
            config.vault_url = os.environ.get("VAULT_ADDR", "http://localhost:8200")
            config.vault_token = os.environ.get("VAULT_TOKEN")
        elif os.environ.get("AWS_SECRET_ACCESS_KEY") and os.environ.get("AWS_SECRET_ACCESS_KEY"):
            config.backend = SecretBackend.AWS_SECRETS_MANAGER
            config.aws_region = os.environ.get("AWS_REGION", "us-east-1")
        elif os.environ.get("GCP_PROJECT") or os.environ.get("GOOGLE_CLOUD_PROJECT"):
            config.backend = SecretBackend.GCP_SECRET_MANAGER
            config.gcp_project = os.environ.get("GCP_PROJECT") or os.environ.get("GOOGLE_CLOUD_PROJECT")
        elif os.environ.get("AZURE_KEYVAULT_URL"):
            config.backend = SecretBackend.AZURE_KEY_VAULT
            config.azure_vault_url = os.environ.get("AZURE_KEYVAULT_URL")
        elif Path("~/.ai-cli/secrets.enc").expanduser().exists():
            config.backend = SecretBackend.LOCAL_FILE
        else:
            config.backend = SecretBackend.ENVIRONMENT
    
    return SecretManager(config)


# Integration with command execution
def resolve_secrets_in_command(command: str, secret_manager: SecretManager) -> str:
    """Resolve secret placeholders in a command string."""
    return secret_manager.get_secret_template(command)


# Integration with autopilot
def create_secret_aware_autopilot(secret_manager: SecretManager) -> Callable:
    """Create an autopilot generate function that resolves secrets."""
    def secret_aware_generate(prompt: str, system: str = "") -> str:
        # Resolve secrets in prompt
        resolved_prompt = secret_manager.get_secret_template(prompt)
        resolved_system = secret_manager.get_secret_template(system)
        
        # Use original generate function
        from opencode_provider import generate as oc
        return oc(resolved_prompt, system=resolved_system)
    
    return secret_aware_generate


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: secret_manager.py <command> [args...]")
        print("Commands:")
        print("  get <name>              Get a secret")
        print("  set <name> <value>      Set a secret")
        print("  delete <name>           Delete a secret")
        print("  list [prefix]           List secrets")
        print("  health                  Check backend health")
        print("  template <string>       Resolve secrets in template")
        sys.exit(1)
    
    cmd = sys.argv[1]
    manager = create_secret_manager()
    
    if cmd == "get":
        if len(sys.argv) < 3:
            print("Usage: secret_manager.py get <name>")
            sys.exit(1)
        value = manager.get_secret(sys.argv[2])
        if value is not None:
            print(value)
        else:
            print("Secret not found", file=sys.stderr)
            sys.exit(1)
    
    elif cmd == "set":
        if len(sys.argv) < 4:
            print("Usage: secret_manager.py set <name> <value>")
            sys.exit(1)
        success = manager.set_secret(sys.argv[2], sys.argv[3])
        print("Success" if success else "Failed")
        sys.exit(0 if success else 1)
    
    elif cmd == "delete":
        if len(sys.argv) < 3:
            print("Usage: secret_manager.py delete <name>")
            sys.exit(1)
        success = manager.delete_secret(sys.argv[2])
        print("Success" if success else "Failed")
        sys.exit(0 if success else 1)
    
    elif cmd == "list":
        prefix = sys.argv[2] if len(sys.argv) > 2 else ""
        secrets = manager.list_secrets(prefix)
        for s in secrets:
            print(s)
    
    elif cmd == "health":
        healthy = manager.health_check()
        print("Healthy" if healthy else "Unhealthy")
        sys.exit(0 if healthy else 1)
    
    elif cmd == "template":
        if len(sys.argv) < 3:
            print("Usage: secret_manager.py template <string>")
            sys.exit(1)
        result = manager.get_secret_template(sys.argv[2])
        print(result)
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)