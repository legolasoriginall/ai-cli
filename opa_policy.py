"""OPA/Rego Policy Engine for ai-cli.

Provides advanced policy-as-code capabilities using Open Policy Agent (OPA)
and Rego language for fine-grained, context-aware authorization decisions.

Features:
- Policy bundles (.tar.gz) with multiple .rego files
- Data documents (JSON/YAML) for context
- Incremental policy evaluation
- Partial evaluation for explainability
- Policy testing framework
- Integration with existing permission system
- Hot-reload of policies
- Decision logging for audit

Requires: opa (binary) or opa-wasm (Python bindings)
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from queue import Queue, Empty


# Check if OPA is available
OPA_AVAILABLE = False
OPA_VERSION = ""
try:
    result = subprocess.run(["opa", "version"], capture_output=True, text=True, timeout=5)
    if result.returncode == 0:
        OPA_AVAILABLE = True
        OPA_VERSION = result.stdout.strip()
except Exception:
    pass


@dataclass
class PolicyDecision:
    """Result of a policy evaluation."""
    allow: bool
    decision_id: str
    policy_path: str
    input_data: dict
    result: dict
    explanation: dict | None = None
    duration_ms: float = 0.0
    timestamp: float = field(default_factory=time.time)
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "allow": self.allow,
            "decision_id": self.decision_id,
            "policy_path": self.policy_path,
            "input": self.input_data,
            "result": self.result,
            "explanation": self.explanation,
            "duration_ms": self.duration_ms,
            "timestamp": self.timestamp,
            "metadata": self.metadata,
        }


@dataclass
class PolicyBundle:
    """A loaded policy bundle."""
    name: str
    path: Path
    modules: dict[str, str]  # module_name -> rego source
    data: dict = field(default_factory=dict)
    loaded_at: float = field(default_factory=time.time)
    version: str = ""


class OPAPolicyEngine:
    """OPA/Rego policy engine for authorization decisions."""
    
    def __init__(
        self,
        policy_dir: Path | str = "~/.ai-cli/policies",
        data_dir: Path | str = "~/.ai-cli/policy-data",
        default_decision: str = "data.ai.authz.allow",
    ):
        self.policy_dir = Path(policy_dir).expanduser()
        self.data_dir = Path(data_dir).expanduser()
        self.default_decision = default_decision
        self._bundles: dict[str, PolicyBundle] = {}
        self._lock = threading.RLock()
        self._watch_thread: threading.Thread | None = None
        self._stop_watching = threading.Event()
        self._decision_log: Queue = Queue()
        self._log_callback: Callable[[PolicyDecision], None] | None = None
        
        # Create directories
        self.policy_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)
    
    def load_bundle(self, name: str, path: Path | str | None = None) -> PolicyBundle:
        """Load a policy bundle from a directory or .tar.gz file."""
        if path is None:
            path = self.policy_dir / name
        else:
            path = Path(path)
        
        if not path.exists():
            raise FileNotFoundError(f"Policy bundle not found: {path}")
        
        modules = {}
        data = {}
        
        if path.is_dir():
            # Load .rego files
            for rego_file in path.rglob("*.rego"):
                rel_path = rego_file.relative_to(path)
                module_name = str(rel_path.with_suffix("")).replace("/", ".")
                modules[module_name] = rego_file.read_text(encoding="utf-8")
            
            # Load data files
            for data_file in path.rglob("*.json"):
                rel_path = data_file.relative_to(path)
                key = str(rel_path.with_suffix("")).replace("/", ".")
                data[key] = json.loads(data_file.read_text())
            for data_file in path.rglob("*.yaml"):
                try:
                    import yaml
                    rel_path = data_file.relative_to(path)
                    key = str(rel_path.with_suffix("")).replace("/", ".")
                    data[key] = yaml.safe_load(data_file.read_text())
                except ImportError:
                    pass
        elif path.suffix in (".gz", ".tar.gz", ".tgz"):
            # Extract and load from tarball
            import tarfile
            with tempfile.TemporaryDirectory() as tmpdir:
                with tarfile.open(path, "r:gz") as tar:
                    tar.extractall(tmpdir)
                return self.load_bundle(name, Path(tmpdir))
        
        bundle = PolicyBundle(
            name=name,
            path=path,
            modules=modules,
            data=data,
        )
        
        with self._lock:
            self._bundles[name] = bundle
        
        return bundle
    
    def unload_bundle(self, name: str) -> bool:
        """Unload a policy bundle."""
        with self._lock:
            if name in self._bundles:
                del self._bundles[name]
                return True
        return False
    
    def list_bundles(self) -> list[dict]:
        """List loaded policy bundles."""
        with self._lock:
            return [
                {
                    "name": b.name,
                    "path": str(b.path),
                    "modules": list(b.modules.keys()),
                    "data_keys": list(b.data.keys()),
                    "loaded_at": b.loaded_at,
                }
                for b in self._bundles.values()
            ]
    
    def evaluate(
        self,
        input_data: dict,
        bundle_name: str | None = None,
        decision: str | None = None,
        explain: str = "notes",  # "notes", "full", "debug"
        metrics: bool = True,
    ) -> PolicyDecision:
        """Evaluate a policy decision."""
        if not OPA_AVAILABLE:
            raise RuntimeError("OPA not available. Install OPA: https://www.openpolicyagent.org/docs/latest/#running-opa")
        
        start_time = time.time()
        decision = decision or self.default_decision
        
        # Prepare input
        eval_input = {
            "input": input_data,
        }
        
        # Add bundle data if specified
        with self._lock:
            if bundle_name and bundle_name in self._bundles:
                bundle = self._bundles[bundle_name]
                eval_input["data"] = bundle.data
        
        # Write input to temp file
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(eval_input, f)
            input_file = f.name
        
        try:
            # Build OPA command
            cmd = ["opa", "eval"]
            
            # Add policy modules
            with self._lock:
                if bundle_name and bundle_name in self._bundles:
                    bundle = self._bundles[bundle_name]
                    # Write modules to temp files
                    with tempfile.TemporaryDirectory() as tmpdir:
                        for module_name, source in bundle.modules.items():
                            module_path = Path(tmpdir) / f"{module_name}.rego"
                            module_path.parent.mkdir(parents=True, exist_ok=True)
                            module_path.write_text(source)
                        cmd.extend(["-d", tmpdir])
                else:
                    # Use all loaded bundles
                    for bundle in self._bundles.values():
                        with tempfile.TemporaryDirectory() as tmpdir:
                            for module_name, source in bundle.modules.items():
                                module_path = Path(tmpdir) / f"{module_name}.rego"
                                module_path.parent.mkdir(parents=True, exist_ok=True)
                                module_path.write_text(source)
                            cmd.extend(["-d", tmpdir])
                            break  # Just use first bundle for now
            
            cmd.extend([
                "-i", input_file,
                "-f", "json",
                decision,
            ])
            
            if explain != "none":
                cmd.extend(["--explain", explain])
            if metrics:
                cmd.extend(["--metrics"])
            
            # Run OPA
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            duration_ms = (time.time() - start_time) * 1000
            
            if result.returncode != 0:
                # OPA returns non-zero for deny decisions too, check stderr
                if "undefined decision" in result.stderr or "parse error" in result.stderr:
                    raise RuntimeError(f"OPA evaluation error: {result.stderr}")
            
            # Parse result
            output = json.loads(result.stdout) if result.stdout.strip() else {"result": []}
            
            # Extract decision
            allow = False
            result_data = {}
            explanation = None
            
            if output.get("result"):
                for res in output["result"]:
                    if "expressions" in res:
                        for expr in res["expressions"]:
                            if expr.get("value") is not None:
                                allow = bool(expr["value"])
                                result_data = expr["value"]
                            if "metrics" in expr:
                                result_data["metrics"] = expr["metrics"]
                    if "explanation" in res:
                        explanation = res["explanation"]
            
            decision_id = f"dec_{int(time.time() * 1000000)}"
            
            policy_decision = PolicyDecision(
                allow=allow,
                decision_id=decision_id,
                policy_path=decision,
                input_data=input_data,
                result=result_data,
                explanation=explanation,
                duration_ms=duration_ms,
                metadata={"bundle": bundle_name, "opa_version": OPA_VERSION},
            )
            
            # Log decision
            self._log_decision(policy_decision)
            
            return policy_decision
            
        finally:
            os.unlink(input_file)
    
    def _log_decision(self, decision: PolicyDecision) -> None:
        """Log a decision to the decision log."""
        self._decision_log.put(decision)
        if self._log_callback:
            try:
                self._log_callback(decision)
            except Exception:
                pass
    
    def set_log_callback(self, callback: Callable[[PolicyDecision], None]) -> None:
        """Set a callback for decision logging."""
        self._log_callback = callback
    
    def get_recent_decisions(self, limit: int = 100) -> list[PolicyDecision]:
        """Get recent decisions from the log."""
        decisions = []
        try:
            while len(decisions) < limit:
                decisions.append(self._decision_log.get_nowait())
        except Empty:
            pass
        return decisions
    
    def start_watching(self, interval: float = 5.0) -> None:
        """Start watching for policy changes."""
        if self._watch_thread and self._watch_thread.is_alive():
            return
        
        self._stop_watching.clear()
        self._watch_thread = threading.Thread(target=self._watch_loop, args=(interval,), daemon=True)
        self._watch_thread.start()
    
    def stop_watching(self) -> None:
        """Stop watching for policy changes."""
        self._stop_watching.set()
        if self._watch_thread:
            self._watch_thread.join(timeout=2)
    
    def _watch_loop(self, interval: float) -> None:
        """Watch loop for policy changes."""
        last_modified: dict[str, float] = {}
        
        while not self._stop_watching.is_set():
            try:
                # Check for changes in policy directory
                for policy_path in self.policy_dir.iterdir():
                    if policy_path.is_dir():
                        name = policy_path.name
                        mtime = policy_path.stat().st_mtime
                        if name not in last_modified or last_modified[name] < mtime:
                            last_modified[name] = mtime
                            try:
                                self.load_bundle(name)
                                print(f"[OPA] Reloaded policy bundle: {name}")
                            except Exception as e:
                                print(f"[OPA] Failed to reload {name}: {e}")
            except Exception:
                pass
            
            time.sleep(interval)
    
    def test_policy(
        self,
        test_file: Path,
        bundle_name: str | None = None,
    ) -> dict:
        """Run OPA policy tests."""
        if not OPA_AVAILABLE:
            raise RuntimeError("OPA not available")
        
        cmd = ["opa", "test", "-v"]
        
        with self._lock:
            if bundle_name and bundle_name in self._bundles:
                bundle = self._bundles[bundle_name]
                with tempfile.TemporaryDirectory() as tmpdir:
                    for module_name, source in bundle.modules.items():
                        module_path = Path(tmpdir) / f"{module_name}.rego"
                        module_path.parent.mkdir(parents=True, exist_ok=True)
                        module_path.write_text(source)
                    # Copy test file
                    import shutil
                    shutil.copy(test_file, Path(tmpdir) / test_file.name)
                    cmd.append(tmpdir)
            else:
                cmd.append(str(self.policy_dir))
        
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        
        return {
            "passed": result.returncode == 0,
            "stdout": result.stdout,
            "stderr": result.stderr,
        }
    
    def partial_eval(
        self,
        input_data: dict,
        decision: str | None = None,
    ) -> dict:
        """Perform partial evaluation for explainability."""
        if not OPA_AVAILABLE:
            raise RuntimeError("OPA not available")
        
        decision = decision or self.default_decision
        eval_input = {"input": input_data}
        
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(eval_input, f)
            input_file = f.name
        
        try:
            cmd = ["opa", "eval", "--partial", "-i", input_file]
            
            with self._lock:
                for bundle in self._bundles.values():
                    with tempfile.TemporaryDirectory() as tmpdir:
                        for module_name, source in bundle.modules.items():
                            module_path = Path(tmpdir) / f"{module_name}.rego"
                            module_path.parent.mkdir(parents=True, exist_ok=True)
                            module_path.write_text(source)
                        cmd.extend(["-d", tmpdir])
                        break
            
            cmd.extend(["-f", "json", decision or self.default_decision])
            
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            
            if result.returncode != 0:
                raise RuntimeError(f"Partial evaluation failed: {result.stderr}")
            
            return json.loads(result.stdout) if result.stdout.strip() else {}
            
        finally:
            os.unlink(input_file)


# Built-in policy templates
BUILTIN_POLICIES = {
    "ai.authz": """
package ai.authz

# Default deny
default allow = false

# Allow if user has explicit grant for the path
allow {
    input.path
    input.action
    grant := data.grants[input.path][input.action]
    grant == true
}

# Allow if user is admin
allow {
    input.user.role == "admin"
}

# Allow read access to public paths
allow {
    input.action == "read"
    startswith(input.path, "/public/")
}

# Allow if command is in allowlist
allow {
    input.command
    input.command in data.allowlist.commands
}

# Deny dangerous commands without explicit approval
deny {
    input.command
    dangerous := data.dangerous_commands[input.command]
    dangerous == true
    not input.approved
}

# Require approval for dangerous commands
allow {
    input.command
    dangerous := data.dangerous_commands[input.command]
    dangerous == true
    input.approved == true
}

# Audit all decisions
audit := {decision: allow}
""",
    
    "ai.sandbox": """
package ai.sandbox

default allow = false

# Allow sandboxed execution if backend is available
allow {
    input.sandbox == true
    backend := data.sandbox.backends[_]
    backend.available == true
}

# Require specific backend for high-risk operations
allow {
    input.risk_level == "high"
    input.sandbox == true
    input.sandbox_backend in ["gvisor", "firejail"]
}

# Deny if no sandbox for high-risk
deny {
    input.risk_level == "high"
    input.sandbox == false
}
""",
    
    "ai.network": """
package ai.network

default allow = false

# Allow localhost connections
allow {
    input.destination
    net.cidr_contains("127.0.0.1/32", input.destination.ip)
}

# Allow private networks if configured
allow {
    input.destination
    net.cidr_contains("10.0.0.0/8", input.destination.ip)
    data.network.allow_private == true
}

# Allow configured egress destinations
allow {
    input.destination
    allowed := data.egress_allowed[_]
    allowed.host == input.destination.host
    allowed.port == input.destination.port
}

# Deny metadata endpoints
deny {
    input.destination
    input.destination.host == "169.254.169.254"
}
""",
}


def create_default_policies(policy_dir: Path) -> None:
    """Create default policy files."""
    policy_dir.mkdir(parents=True, exist_ok=True)
    
    for name, content in BUILTIN_POLICIES.items():
        file_path = policy_dir / f"{name.replace('.', '/')}.rego"
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content)
    
    # Create sample data
    data_dir = policy_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    
    (data_dir / "grants.json").write_text(json.dumps({
        "/home/user": {"read": True, "write": True},
        "/tmp": {"read": True, "write": True},
        "/etc": {"read": True, "write": False},
    }, indent=2))
    
    (data_dir / "allowlist.json").write_text(json.dumps({
        "commands": ["ls", "cat", "grep", "find", "echo", "pwd"],
    }, indent=2))
    
    (data_dir / "dangerous_commands.json").write_text(json.dumps({
        "rm -rf /": True,
        "mkfs.ext4": True,
        "dd if=/dev/zero": True,
        "reboot": True,
        "shutdown": True,
    }, indent=2))
    
    (data_dir / "sandbox.json").write_text(json.dumps({
        "backends": [
            {"name": "bwrap", "available": True},
            {"name": "gvisor", "available": False},
            {"name": "firejail", "available": False},
        ],
    }, indent=2))
    
    (data_dir / "network.json").write_text(json.dumps({
        "allow_private": False,
        "egress_allowed": [
            {"host": "api.github.com", "port": 443},
            {"host": "registry.npmjs.org", "port": 443},
        ],
    }, indent=2))


def integrate_with_permissions(engine: OPAPolicyEngine) -> Callable:
    """Create a permission check function that uses OPA."""
    def check_permission(command: str, path: str, action: str, user: dict | None = None, approved: bool = False) -> tuple[bool, str]:
        input_data = {
            "command": command,
            "path": path,
            "action": action,
            "user": user or {"role": "user"},
            "approved": approved,
        }
        
        try:
            decision = engine.evaluate(input_data, decision="data.ai.authz.allow")
            if decision.allow:
                return True, ""
            else:
                return False, f"OPA policy denied: {decision.result}"
        except Exception as e:
            # Fail open with warning
            return True, f"OPA evaluation failed (fail-open): {e}"
    
    return check_permission


if __name__ == "__main__":
    import sys
    
    if not OPA_AVAILABLE:
        print("OPA not available. Install: https://www.openpolicyagent.org/docs/latest/#running-opa", file=sys.stderr)
        sys.exit(1)
    
    if len(sys.argv) < 2:
        print("Usage: opa_policy.py <command> [args...]")
        print("Commands:")
        print("  init [dir]              Create default policies")
        print("  eval <input.json>       Evaluate policy")
        print("  test [dir]              Run policy tests")
        print("  serve                   Start OPA server (for development)")
        sys.exit(1)
    
    cmd = sys.argv[1]
    
    if cmd == "init":
        dir_path = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("~/.ai-cli/policies").expanduser()
        create_default_policies(dir_path)
        print(f"Created default policies in {dir_path}")
    
    elif cmd == "eval":
        if len(sys.argv) < 3:
            print("Usage: opa_policy.py eval <input.json>")
            sys.exit(1)
        input_file = Path(sys.argv[2])
        input_data = json.loads(input_file.read_text())
        
        engine = OPAPolicyEngine()
        create_default_policies(engine.policy_dir)
        engine.load_bundle("default")
        
        decision = engine.evaluate(input_data)
        print(json.dumps(decision.to_dict(), indent=2))
    
    elif cmd == "test":
        test_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("~/.ai-cli/policies").expanduser()
        engine = OPAPolicyEngine(policy_dir=test_dir)
        engine.load_bundle("default")
        
        result = engine.test_policy(test_dir / "test.rego")
        print(json.dumps(result, indent=2))
    
    elif cmd == "serve":
        # Start OPA server for development
        subprocess.run(["opa", "run", "--server", "--addr", "localhost:8181", str(Path("~/.ai-cli/policies").expanduser())])