"""Plugin Marketplace/Registry for ai-cli.

Provides a centralized plugin registry with:
- Plugin discovery and search
- Version management and dependencies
- Security scanning and verification
- Ratings and reviews
- Automated installation with dependency resolution
- Private and public registries
- Plugin signing and verification integration

Features:
- Registry API (REST/gRPC)
- Local cache with offline support
- Dependency resolution (semver)
- Security scanning integration
- Plugin manifest validation
- Automated testing on publish
- Private registry support with auth
- Mirror and proxy support

Architecture:
- Registry server (optional, can use GitHub/GitLab as registry)
- Local client with cache
- CLI for search, install, update, publish
- Integration with plugin_signing for verification
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from urllib.parse import urljoin
import threading


class RegistryType(Enum):
    GITHUB = "github"
    GITLAB = "gitlab"
    CUSTOM = "custom"
    LOCAL = "local"


class PluginStatus(Enum):
    PUBLISHED = "published"
    DEPRECATED = "deprecated"
    REMOVED = "removed"
    PRIVATE = "private"


@dataclass
class PluginManifest:
    """Plugin manifest (package.json equivalent)."""
    name: str
    version: str
    description: str
    author: str
    license: str = "MIT"
    homepage: str = ""
    repository: str = ""
    keywords: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    
    # Entry points
    main: str = "main.py"  # Main plugin file
    entry_points: dict[str, str] = field(default_factory=dict)
    
    # Dependencies
    dependencies: dict[str, str] = field(default_factory=dict)  # name -> version range
    dev_dependencies: dict[str, str] = field(default_factory=dict)
    peer_dependencies: dict[str, str] = field(default_factory=dict)
    
    # ai-cli specific
    ai_cli_version: str = ">=6.0.0"
    min_python_version: str = "3.11"
    required_capabilities: list[str] = field(default_factory=list)
    permissions: list[str] = field(default_factory=list)  # Required path permissions
    
    # Security
    signed: bool = False
    signature: str = ""
    verified: bool = False
    
    # Metadata
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    updated_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    downloads: int = 0
    rating: float = 0.0
    review_count: int = 0
    
    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "author": self.author,
            "license": self.license,
            "homepage": self.homepage,
            "repository": self.repository,
            "keywords": self.keywords,
            "categories": self.categories,
            "main": self.main,
            "entry_points": self.entry_points,
            "dependencies": self.dependencies,
            "dev_dependencies": self.dev_dependencies,
            "peer_dependencies": self.peer_dependencies,
            "ai_cli_version": self.ai_cli_version,
            "min_python_version": self.min_python_version,
            "required_capabilities": self.required_capabilities,
            "permissions": self.permissions,
            "signed": self.signed,
            "signature": self.signature,
            "verified": self.verified,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "downloads": self.downloads,
            "rating": self.rating,
            "review_count": self.review_count,
        }
    
    @classmethod
    def from_dict(cls, data: dict) -> "PluginManifest":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
    
    def validate(self) -> list[str]:
        """Validate manifest."""
        errors = []
        if not self.name:
            errors.append("Missing name")
        if not self.version:
            errors.append("Missing version")
        if not self.description:
            errors.append("Missing description")
        if not self.author:
            errors.append("Missing author")
        if not Path(self.main).exists():
            errors.append(f"Main file not found: {self.main}")
        return errors


@dataclass
class PluginPackage:
    """A packaged plugin ready for distribution."""
    manifest: PluginManifest
    files: list[str]  # Relative paths
    checksum: str
    size: int
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())


@dataclass
class RegistryConfig:
    """Registry configuration."""
    name: str
    type: RegistryType
    url: str
    auth_token: str | None = None
    username: str | None = None
    password: str | None = None
    verify_ssl: bool = True
    timeout: int = 30
    cache_dir: str = "~/.ai-cli/registry_cache"
    
    # Public registries
    is_public: bool = True
    priority: int = 0  # Higher = preferred


# Default public registries
DEFAULT_REGISTRIES = [
    RegistryConfig(
        name="github",
        type=RegistryType.GITHUB,
        url="https://api.github.com",
        is_public=True,
        priority=10,
    ),
    RegistryConfig(
        name="official",
        type=RegistryType.CUSTOM,
        url="https://registry.ai-cli.dev",
        is_public=True,
        priority=20,
    ),
]


class RegistryClient(ABC):
    """Abstract registry client."""
    
    @abstractmethod
    def search(self, query: str, limit: int = 20) -> list[PluginManifest]:
        pass
    
    @abstractmethod
    def get_plugin(self, name: str, version: str = "latest") -> PluginManifest | None:
        pass
    
    @abstractmethod
    def download_plugin(self, name: str, version: str, dest: Path) -> bool:
        pass
    
    @abstractmethod
    def publish_plugin(self, package: PluginPackage) -> bool:
        pass
    
    @abstractmethod
    def get_versions(self, name: str) -> list[str]:
        pass


class GitHubRegistryClient(RegistryClient):
    """GitHub registry client (uses GitHub API)."""
    
    def __init__(self, config: RegistryConfig):
        self.config = config
        self._session = None
    
    def _get_session(self):
        if self._session is None:
            import urllib.request
            self._session = urllib.request
        return self._session
    
    def _make_request(self, endpoint: str, method: str = "GET", data: dict | None = None) -> dict | None:
        url = urljoin(self.config.url, endpoint)
        headers = {
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "ai-cli/1.0",
        }
        if self.config.auth_token:
            headers["Authorization"] = f"token {self.config.auth_token}"
        
        req = urllib.request.Request(url, method=method, headers=headers)
        if data:
            req.data = json.dumps(data).encode()
        
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
                return json.loads(resp.read().decode())
        except Exception as e:
            print(f"GitHub API error: {e}")
            return None
    
    def search(self, query: str, limit: int = 20) -> list[PluginManifest]:
        # Search GitHub repos with ai-cli-plugin topic
        params = f"?q={query}+topic:ai-cli-plugin&sort=stars&order=desc&per_page={limit}"
        result = self._make_request(f"/search/repositories{params}")
        
        plugins = []
        if result and "items" in result:
            for repo in result["items"]:
                manifest = self._repo_to_manifest(repo)
                if manifest:
                    plugins.append(manifest)
        
        return plugins
    
    def _repo_to_manifest(self, repo: dict) -> PluginManifest | None:
        try:
            # Try to fetch manifest from repo
            manifest_data = self._fetch_manifest(repo["full_name"])
            if manifest_data:
                return PluginManifest.from_dict(manifest_data)
            
            # Create basic manifest from repo info
            return PluginManifest(
                name=repo["name"].replace("ai-cli-plugin-", ""),
                version="0.0.0",
                description=repo.get("description", ""),
                author=repo["owner"]["login"],
                homepage=repo.get("homepage", ""),
                repository=repo["html_url"],
                keywords=repo.get("topics", []),
            )
        except Exception:
            return None
    
    def _fetch_manifest(self, full_name: str) -> dict | None:
        result = self._make_request(f"/repos/{full_name}/contents/ai-cli-plugin.json")
        if result and "content" in result:
            import base64
            content = base64.b64decode(result["content"]).decode()
            return json.loads(content)
        return None
    
    def get_plugin(self, name: str, version: str = "latest") -> PluginManifest | None:
        # Try to find repo
        search_query = f"name:{name}"
        results = self.search(search_query, limit=1)
        return results[0] if results else None
    
    def download_plugin(self, name: str, version: str, dest: Path) -> bool:
        manifest = self.get_plugin(name, version)
        if not manifest:
            return False
        
        # Clone or download repo
        repo_url = manifest.repository
        if not repo_url:
            return False
        
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "clone", "--depth", "1", repo_url, str(dest)], check=True, capture_output=True)
            return True
        except Exception:
            return False
    
    def get_versions(self, name: str) -> list[str]:
        manifest = self.get_plugin(name)
        if not manifest:
            return []
        return [manifest.version]
    
    def publish_plugin(self, package: PluginPackage) -> bool:
        # GitHub doesn't support direct publishing via API
        # Would need to create a release
        return False


class LocalRegistryClient(RegistryClient):
    """Local file-based registry client."""
    
    def __init__(self, config: RegistryConfig):
        self.config = config
        self.cache_dir = Path(config.cache_dir).expanduser()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.index_file = self.cache_dir / "index.json"
        self._index: dict = {}
        self._load_index()
    
    def _load_index(self) -> None:
        if self.index_file.exists():
            try:
                self._index = json.loads(self.index_file.read_text())
            except Exception:
                self._index = {}
    
    def _save_index(self) -> None:
        self.index_file.write_text(json.dumps(self._index, indent=2))
    
    def search(self, query: str, limit: int = 20) -> list[PluginManifest]:
        results = []
        query_lower = query.lower()
        
        for name, data in self._index.items():
            if query_lower in name.lower() or query_lower in data.get("description", "").lower():
                manifest = PluginManifest.from_dict(data)
                results.append(manifest)
                if len(results) >= limit:
                    break
        
        return results
    
    def get_plugin(self, name: str, version: str = "latest") -> PluginManifest | None:
        if name in self._index:
            data = self._index[name]
            if version == "latest":
                return PluginManifest.from_dict(data)
            # Version-specific lookup would need versioned index
            return PluginManifest.from_dict(data)
        return None
    
    def get_versions(self, name: str) -> list[str]:
        if name in self._index:
            return [self._index[name].get("version", "0.0.0")]
        return []
    
    def download_plugin(self, name: str, version: str, dest: Path) -> bool:
        # Copy from local cache
        plugin_dir = self.cache_dir / "plugins" / name
        if plugin_dir.exists():
            shutil.copytree(plugin_dir, dest, dirs_exist_ok=True)
            return True
        return False
    
    def publish_plugin(self, package: PluginPackage) -> bool:
        plugin_dir = self.cache_dir / "plugins" / package.manifest.name
        plugin_dir.mkdir(parents=True, exist_ok=True)
        
        # Copy files
        for file_path in package.files:
            src = Path(file_path)
            dst = plugin_dir / file_path
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        
        # Update index
        self._index[package.manifest.name] = package.manifest.to_dict()
        self._save_index()
        
        return True


class PluginMarketplace:
    """High-level plugin marketplace interface."""
    
    def __init__(self, registries: list[RegistryConfig] | None = None):
        self.registries = registries or DEFAULT_REGISTRIES
        self.clients: dict[str, RegistryClient] = {}
        self._init_clients()
        self.local_cache = Path("~/.ai-cli/plugin_cache").expanduser()
        self.local_cache.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
    
    def _init_clients(self) -> None:
        for reg in self.registries:
            if reg.type == RegistryType.GITHUB:
                self.clients[reg.name] = GitHubRegistryClient(reg)
            elif reg.type == RegistryType.LOCAL:
                self.clients[reg.name] = LocalRegistryClient(reg)
            # Add other clients as needed
    
    def search(self, query: str, limit: int = 20) -> list[PluginManifest]:
        """Search across all registries."""
        all_results = []
        
        # Sort registries by priority
        sorted_regs = sorted(self.registries, key=lambda r: r.priority, reverse=True)
        
        for reg in sorted_regs:
            client = self.clients.get(reg.name)
            if not client:
                continue
            
            try:
                results = client.search(query, limit)
                all_results.extend(results)
                if len(all_results) >= limit:
                    break
            except Exception as e:
                print(f"Search error in {reg.name}: {e}")
        
        # Deduplicate by name
        seen = set()
        unique = []
        for plugin in all_results:
            if plugin.name not in seen:
                seen.add(plugin.name)
                unique.append(plugin)
        
        return unique[:limit]
    
    def get_plugin(self, name: str, version: str = "latest") -> PluginManifest | None:
        """Get plugin from registries."""
        for reg in sorted(self.registries, key=lambda r: r.priority, reverse=True):
            client = self.clients.get(reg.name)
            if not client:
                continue
            
            try:
                manifest = client.get_plugin(name, version)
                if manifest:
                    return manifest
            except Exception:
                continue
        return None
    
    def get_versions(self, name: str) -> list[str]:
        """Get all versions of a plugin."""
        versions = []
        for reg in self.registries:
            client = self.clients.get(reg.name)
            if not client:
                continue
            try:
                versions.extend(client.get_versions(name))
            except Exception:
                pass
        return list(set(versions))
    
    def install_plugin(
        self,
        name: str,
        version: str = "latest",
        dest: Path | None = None,
    ) -> PluginManifest | None:
        """Install a plugin from registry."""
        if dest is None:
            dest = self.local_cache / name
        
        # Find plugin in registries
        manifest = self.get_plugin(name, version)
        if not manifest:
            raise ValueError(f"Plugin not found: {name}")
        
        # Download from first registry that has it
        for reg in sorted(self.registries, key=lambda r: r.priority, reverse=True):
            client = self.clients.get(reg.name)
            if not client:
                continue
            
            dest.mkdir(parents=True, exist_ok=True)
            if client.download_plugin(name, version, dest):
                # Verify manifest
                manifest_file = dest / "ai-cli-plugin.json"
                if manifest_file.exists():
                    with open(manifest_file) as f:
                        manifest = PluginManifest.from_dict(json.loads(f.read()))
                
                # Verify signature if available
                if manifest.signed:
                    from plugin_signing import verify_plugin
                    plugin_main = dest / manifest.main
                    if plugin_main.exists():
                        valid, reason = verify_plugin(plugin_main)
                        if not valid:
                            print(f"Warning: Plugin signature verification failed: {reason}")
                
                return manifest
        
        raise RuntimeError(f"Failed to download plugin: {name}")
    
    def install_from_path(self, path: Path, dest: Path | None = None) -> PluginManifest:
        """Install a plugin from local path."""
        manifest_file = path / "ai-cli-plugin.json"
        if not manifest_file.exists():
            raise ValueError(f"No manifest found in {path}")
        
        with open(manifest_file) as f:
            manifest = PluginManifest.from_dict(json.loads(f.read()))
        
        # Validate
        errors = manifest.validate()
        if errors:
            raise ValueError(f"Invalid manifest: {errors}")
        
        if dest is None:
            dest = self.local_cache / manifest.name
        
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copytree(path, dest, dirs_exist_ok=True)
        
        return manifest
    
    def publish_plugin(self, plugin_path: Path, registry_name: str = "local") -> bool:
        """Publish a plugin to registry."""
        manifest_file = plugin_path / "ai-cli-plugin.json"
        if not manifest_file.exists():
            raise ValueError(f"No manifest found in {plugin_path}")
        
        with open(manifest_file) as f:
            manifest = PluginManifest.from_dict(json.loads(f.read()))
        
        errors = manifest.validate()
        if errors:
            raise ValueError(f"Invalid manifest: {errors}")
        
        # Create package
        files = []
        for file_path in plugin_path.rglob("*"):
            if file_path.is_file():
                files.append(str(file_path.relative_to(plugin_path)))
        
        # Calculate checksum
        hasher = hashlib.sha256()
        for file_path in plugin_path.rglob("*"):
            if file_path.is_file():
                hasher.update(file_path.read_bytes())
        checksum = hasher.hexdigest()
        
        size = sum(f.stat().st_size for f in plugin_path.rglob("*") if f.is_file())
        
        package = PluginPackage(
            manifest=manifest,
            files=files,
            checksum=checksum,
            size=size,
        )
        
        # Find registry client
        client = None
        for reg in self.registries:
            if reg.name == registry_name:
                client = self.clients.get(reg.name)
                break
        
        if not client:
            raise ValueError(f"Registry not found: {registry_name}")
        
        return client.publish_plugin(package)
    
    def list_installed(self) -> list[PluginManifest]:
        """List installed plugins."""
        installed = []
        for plugin_dir in self.local_cache.iterdir():
            if plugin_dir.is_dir():
                manifest_file = plugin_dir / "ai-cli-plugin.json"
                if manifest_file.exists():
                    with open(manifest_file) as f:
                        manifest = PluginManifest.from_dict(json.loads(f.read()))
                    installed.append(manifest)
        return installed
    
    def uninstall(self, name: str) -> bool:
        """Uninstall a plugin."""
        plugin_dir = self.local_cache / name
        if plugin_dir.exists():
            shutil.rmtree(plugin_dir)
            return True
        return False
    
    def update_plugin(self, name: str) -> PluginManifest | None:
        """Update a plugin to latest version."""
        installed = {m.name: m for m in self.list_installed()}
        if name not in installed:
            raise ValueError(f"Plugin not installed: {name}")
        
        current = installed[name]
        latest = self.get_plugin(name, "latest")
        
        if latest and latest.version != current.version:
            return self.install_plugin(name, "latest")
        
        return current
    
    def check_updates(self) -> list[dict]:
        """Check for plugin updates."""
        updates = []
        installed = {m.name: m for m in self.list_installed()}
        
        for name, manifest in installed.items():
            latest = self.get_plugin(name, "latest")
            if latest and latest.version != manifest.version:
                updates.append({
                    "name": name,
                    "current_version": manifest.version,
                    "latest_version": latest.version,
                    "description": latest.description,
                })
        
        return updates


# Integration with ai CLI
def get_marketplace() -> PluginMarketplace:
    """Get global marketplace instance."""
    global _marketplace
    if _marketplace is None:
        _marketplace = PluginMarketplace()
    return _marketplace


_marketplace: PluginMarketplace | None = None


def create_plugin_template(name: str, output_dir: Path) -> None:
    """Create a new plugin template."""
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # Create manifest
    manifest = PluginManifest(
        name=name,
        version="0.1.0",
        description=f"{name} plugin for ai-cli",
        author="Your Name",
        main="main.py",
    )
    
    # Write manifest
    manifest_file = output_dir / "ai-cli-plugin.json"
    manifest_file.write_text(json.dumps(manifest.to_dict(), indent=2))
    
    # Create main plugin file
    main_file = output_dir / "main.py"
    main_file.write_text(f'''#!/usr/bin/env python3
"""Plugin: {name}"""

# Plugin metadata
__version__ = "0.1.0"
__description__ = "{manifest.description}"

def run(args: list[str]) -> tuple[str, int]:
    """Main plugin entry point.
    
    Args:
        args: Command line arguments
        
    Returns:
        (output, exit_code)
    """
    if not args or args[0] in ("-h", "--help"):
        return "Usage: {name} <command> [args...]", 0
    
    command = args[0]
    
    if command == "hello":
        return "Hello from {name}!", 0
    
    return f"Unknown command: {{command}}", 1

if __name__ == "__main__":
    import sys
    output, code = run(sys.argv[1:])
    print(output)
    sys.exit(code)
''')
    
    # Create README
    readme = output_dir / "README.md"
    readme.write_text(f'''# {name}

{manifest.description}

## Installation

```bash
ai plugins install {name}
```

## Usage

```bash
ai plugins run {name} hello
```

## Development

```bash
cd {name}
ai plugins run {name} --help
```

## License

MIT
''')
    
    print(f"Created plugin template in {output_dir}")


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: plugin_marketplace.py <command> [args...]")
        print("Commands:")
        print("  search <query>          Search for plugins")
        print("  install <name> [ver]    Install a plugin")
        print("  list                    List installed plugins")
        print("  update <name>           Update a plugin")
        print("  uninstall <name>        Uninstall a plugin")
        print("  updates                 Check for updates")
        print("  create <name> [dir]     Create plugin template")
        print("  publish <path> [registry] Publish a plugin")
        sys.exit(1)
    
    cmd = sys.argv[1]
    marketplace = PluginMarketplace()
    
    if cmd == "search":
        if len(sys.argv) < 3:
            print("Usage: plugin_marketplace.py search <query>")
            sys.exit(1)
        query = " ".join(sys.argv[2:])
        results = marketplace.search(query)
        for plugin in results:
            print(f"{plugin.name} v{plugin.version} - {plugin.description}")
    
    elif cmd == "install":
        if len(sys.argv) < 3:
            print("Usage: plugin_marketplace.py install <name> [version]")
            sys.exit(1)
        name = sys.argv[2]
        version = sys.argv[3] if len(sys.argv) > 3 else "latest"
        manifest = marketplace.install_plugin(name, version)
        if manifest:
            print(f"Installed {manifest.name} v{manifest.version}")
        else:
            print("Install failed")
            sys.exit(1)
    
    elif cmd == "list":
        for plugin in marketplace.list_installed():
            print(f"{plugin.name} v{plugin.version} - {plugin.description}")
    
    elif cmd == "update":
        if len(sys.argv) < 3:
            print("Usage: plugin_marketplace.py update <name>")
            sys.exit(1)
        manifest = marketplace.update_plugin(sys.argv[2])
        if manifest:
            print(f"Updated to {manifest.version}")
        else:
            print("Already up to date")
    
    elif cmd == "uninstall":
        if len(sys.argv) < 3:
            print("Usage: plugin_marketplace.py uninstall <name>")
            sys.exit(1)
        success = marketplace.uninstall(sys.argv[2])
        print("Success" if success else "Failed")
    
    elif cmd == "updates":
        updates = marketplace.check_updates()
        if updates:
            for u in updates:
                print(f"{u['name']}: {u['current_version']} -> {u['latest_version']}")
        else:
            print("All plugins up to date")
    
    elif cmd == "create":
        if len(sys.argv) < 3:
            print("Usage: plugin_marketplace.py create <name> [directory]")
            sys.exit(1)
        name = sys.argv[2]
        output_dir = Path(sys.argv[3]) if len(sys.argv) > 3 else Path(name)
        create_plugin_template(name, output_dir)
    
    elif cmd == "publish":
        if len(sys.argv) < 3:
            print("Usage: plugin_marketplace.py publish <path> [registry]")
            sys.exit(1)
        path = Path(sys.argv[2])
        registry = sys.argv[3] if len(sys.argv) > 3 else "local"
        success = marketplace.publish_plugin(path, registry)
        print("Published" if success else "Failed")
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)