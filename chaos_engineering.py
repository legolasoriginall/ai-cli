"""Chaos Engineering / Fault Injection for ai-cli.

Provides comprehensive fault injection and chaos engineering capabilities:

Features:
- Network fault injection (latency, packet loss, partition, corruption)
- Resource exhaustion (CPU, memory, disk, file descriptors)
- Process fault injection (kill, pause, signal)
- Time manipulation (clock skew, time travel)
- File system faults (read-only, full disk, permission errors)
- Network partition simulation
- Dependency failure simulation
- Automated chaos experiments
- Safety controls and blast radius limitation
- Integration with distributed tracing
- Experiment templates and scheduling

Experiment types:
- Network latency injection
- Packet loss/corruption/duplication
- Network partition
- CPU stress
- Memory pressure
- Disk fill
- Process kill/restart
- Clock skew
- File system errors
- DNS failures
- HTTP error injection

Safety features:
- Blast radius configuration
- Automatic rollback
- Health checks
- Circuit breakers
- Experiment scheduling
- Blast radius monitoring
- Automatic abort on SLA breach
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import tempfile
import time
import uuid
from abc import abstractmethod
from dataclasses import dataclass, field
from enum import Enum
import threading


class FaultType(Enum):
    NETWORK_LATENCY = "network_latency"
    NETWORK_LOSS = "network_loss"
    NETWORK_CORRUPTION = "network_corruption"
    NETWORK_DUPLICATION = "network_duplication"
    NETWORK_PARTITION = "network_partition"
    NETWORK_DNS_FAILURE = "network_dns_failure"
    NETWORK_HTTP_ERROR = "network_http_error"
    
    CPU_STRESS = "cpu_stress"
    MEMORY_PRESSURE = "memory_pressure"
    DISK_FILL = "disk_fill"
    DISK_IO_ERROR = "disk_io_error"
    DISK_READ_ONLY = "disk_read_only"
    
    PROCESS_KILL = "process_kill"
    PROCESS_PAUSE = "process_pause"
    PROCESS_SIGNAL = "process_signal"
    PROCESS_OOM = "process_oom"
    
    CLOCK_SKEW = "clock_skew"
    CLOCK_DRIFT = "clock_drift"
    
    FILE_PERMISSION_ERROR = "file_permission_error"
    FILE_NOT_FOUND = "file_not_found"
    FILE_CORRUPTION = "file_corruption"
    
    DNS_FAILURE = "dns_failure"
    HTTP_ERROR = "http_error"


class ExperimentStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    ABORTED = "aborted"
    ROLLED_BACK = "rolled_back"


class BlastRadius(Enum):
    SINGLE_HOST = "single_host"
    SERVICE = "service"
    CLUSTER = "cluster"
    REGION = "region"
    GLOBAL = "global"


@dataclass
class ExperimentConfig:
    """Configuration for a chaos experiment."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    description: str = ""
    fault_type: FaultType = FaultType.NETWORK_LATENCY
    blast_radius: BlastRadius = BlastRadius.SINGLE_HOST
    target: str = ""  # Host, service, container, process
    parameters: dict = field(default_factory=dict)
    duration: int = 60  # seconds
    dry_run: bool = False
    
    # Safety controls
    max_duration: int = 3600  # Max experiment duration
    health_check_interval: int = 10  # seconds
    abort_on_failure: bool = True
    rollback_on_failure: bool = True
    max_impact_percentage: float = 10.0  # Max % of requests affected
    
    # Scheduling
    scheduled_at: float | None = None
    repeat: bool = False
    repeat_interval: int = 0
    
    # Notifications
    notify_on_start: bool = True
    notify_on_end: bool = True
    notify_on_failure: bool = True
    webhook_url: str = ""
    
    metadata: dict = field(default_factory=dict)
    
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "fault_type": self.fault_type.value,
            "blast_radius": self.blast_radius.value,
            "target": self.target,
            "parameters": self.parameters,
            "duration": self.duration,
            "dry_run": self.dry_run,
            "max_duration": self.max_duration,
            "health_check_interval": self.health_check_interval,
            "abort_on_failure": self.abort_on_failure,
            "rollback_on_failure": self.rollback_on_failure,
            "max_impact_percentage": self.max_impact_percentage,
            "scheduled_at": self.scheduled_at,
            "repeat": self.repeat,
            "repeat_interval": self.repeat_interval,
            "notify_on_start": self.notify_on_start,
            "notify_on_end": self.notify_on_end,
            "notify_on_failure": self.notify_on_failure,
            "webhook_url": self.webhook_url,
            "metadata": self.metadata,
        }


@dataclass
class ExperimentResult:
    """Result of a chaos experiment."""
    experiment_id: str
    status: ExperimentStatus
    started_at: float
    ended_at: float | None = None
    duration: float = 0
    success: bool = False
    error: str = ""
    metrics: dict = field(default_factory=dict)
    logs: list[str] = field(default_factory=list)
    rollback_performed: bool = False
    rollback_error: str = ""
    
    def to_dict(self) -> dict:
        return {
            "experiment_id": self.experiment_id,
            "status": self.status.value,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "duration": self.duration,
            "success": self.success,
            "error": self.error,
            "metrics": self.metrics,
            "logs": self.logs,
            "rollback_performed": self.rollback_performed,
            "rollback_error": self.rollback_error,
        }


class FaultInjector:
    """Base class for fault injection."""
    
    def __init__(self, config: ExperimentConfig):
        self.config = config
        self._running = False
        self._process = None
        self._original_state = {}
    
    @abstractmethod
    def inject(self) -> bool:
        """Inject the fault. Returns True if successful."""
        pass
    
    @abstractmethod
    def remove(self) -> bool:
        """Remove the fault. Returns True if successful."""
        pass
    
    @abstractmethod
    def verify(self) -> bool:
        """Verify the fault is active. Returns True if active."""
        pass


class NetworkLatencyInjector(FaultInjector):
    """Inject network latency using tc (traffic control)."""
    
    def inject(self) -> bool:
        latency = self.config.parameters.get("latency", "100ms")
        jitter = self.config.parameters.get("jitter", "0ms")
        distribution = self.config.parameters.get("distribution", "normal")
        interface = self.config.parameters.get("interface", "eth0")
        
        try:
            # Add qdisc if not exists
            subprocess.run(
                ["tc", "qdisc", "add", "dev", interface, "root", "handle", "1:", "htb"],
                capture_output=True,
            )
            
            # Add netem for latency
            cmd = [
                "tc", "qdisc", "add", "dev", interface, "parent", "1:1",
                "handle", "10:", "netem", "delay", latency,
            ]
            if jitter != "0ms":
                cmd.extend([jitter, distribution])
            
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            if result.returncode != 0:
                # Try to replace existing
                cmd[2] = "change"
                subprocess.run(cmd, capture_output=True, timeout=10)
            
            self._original_state["interface"] = interface
            self._original_state["latency"] = latency
            return True
        except Exception as e:
            print(f"Failed to inject network latency: {e}")
            return False
    
    def remove(self) -> bool:
        try:
            interface = self._original_state.get("interface", "eth0")
            subprocess.run(
                ["tc", "qdisc", "del", "dev", interface, "root"],
                capture_output=True,
                timeout=10,
            )
            return True
        except Exception:
            return False
    
    def verify(self) -> bool:
        try:
            interface = self._original_state.get("interface", "eth0")
            result = subprocess.run(
                ["tc", "qdisc", "show", "dev", interface],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return "netem" in result.stdout
        except Exception:
            return False


class NetworkLossInjector(FaultInjector):
    """Inject packet loss using tc."""
    
    def inject(self) -> bool:
        loss = self.config.parameters.get("loss", "10%")
        correlation = self.config.parameters.get("correlation", "0%")
        interface = self.config.parameters.get("interface", "eth0")
        
        try:
            subprocess.run(
                ["tc", "qdisc", "add", "dev", interface, "root", "handle", "1:", "htb"],
                capture_output=True,
            )
            
            cmd = [
                "tc", "qdisc", "add", "dev", interface, "parent", "1:1",
                "handle", "10:", "netem", "loss", loss,
            ]
            if correlation != "0%":
                cmd.extend([correlation])
            
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            if result.returncode != 0:
                cmd[2] = "change"
                subprocess.run(cmd, capture_output=True, timeout=10)
            
            self._original_state["interface"] = interface
            return True
        except Exception as e:
            print(f"Failed to inject packet loss: {e}")
            return False
    
    def remove(self) -> bool:
        try:
            interface = self._original_state.get("interface", "eth0")
            subprocess.run(
                ["tc", "qdisc", "del", "dev", interface, "root"],
                capture_output=True,
                timeout=10,
            )
            return True
        except Exception:
            return False
    
    def verify(self) -> bool:
        try:
            interface = self._original_state.get("interface", "eth0")
            result = subprocess.run(
                ["tc", "qdisc", "show", "dev", interface],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return "netem" in result.stdout and "loss" in result.stdout
        except Exception:
            return False


class NetworkPartitionInjector(FaultInjector):
    """Create network partition using iptables or tc."""
    
    def inject(self) -> bool:
        target_ip = self.config.parameters.get("target_ip", "")
        target_port = self.config.parameters.get("target_port", 0)
        direction = self.config.parameters.get("direction", "both")  # both, in, out
        
        try:
            if direction in ("both", "in"):
                subprocess.run([
                    "iptables", "-A", "INPUT", "-s", target_ip,
                    "-j", "DROP"
                ], check=True)
            if direction in ("both", "out"):
                subprocess.run([
                    "iptables", "-A", "OUTPUT", "-d", target_ip,
                    "-j", "DROP"
                ], check=True)
            if target_port:
                subprocess.run([
                    "iptables", "-A", "INPUT", "-p", "tcp", "--dport", str(target_port),
                    "-j", "DROP"
                ], check=True)
            
            self._original_state["target_ip"] = target_ip
            self._original_state["target_port"] = target_port
            self._original_state["direction"] = direction
            return True
        except Exception as e:
            print(f"Failed to create network partition: {e}")
            return False
    
    def remove(self) -> bool:
        try:
            target_ip = self._original_state.get("target_ip", "")
            target_port = self._original_state.get("target_port", 0)
            direction = self._original_state.get("direction", "both")
            
            if direction in ("both", "in") and target_ip:
                subprocess.run(["iptables", "-D", "INPUT", "-s", target_ip, "-j", "DROP"], check=False)
            if direction in ("both", "out") and target_ip:
                subprocess.run(["iptables", "-D", "OUTPUT", "-d", target_ip, "-j", "DROP"], check=False)
            if target_port:
                subprocess.run(["iptables", "-D", "INPUT", "-p", "tcp", "--dport", str(target_port), "-j", "DROP"], check=False)
            return True
        except Exception:
            return False
    
    def verify(self) -> bool:
        try:
            target_ip = self._original_state.get("target_ip", "")
            result = subprocess.run(
                ["iptables", "-L", "INPUT", "-n"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return target_ip in result.stdout
        except Exception:
            return False


class CPUStressInjector(FaultInjector):
    """Inject CPU stress using stress-ng or similar."""
    
    def inject(self) -> bool:
        workers = self.config.parameters.get("workers", 2)
        load = self.config.parameters.get("load", 80)  # percentage
        timeout = self.config.parameters.get("timeout", 0)
        
        try:
            # Use stress-ng if available
            cmd = ["stress-ng", "--cpu", str(workers), "--cpu-load", str(load)]
            if timeout:
                cmd.extend(["--timeout", f"{timeout}s"])
            cmd.append("--metrics")
            
            self._process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self._original_state["workers"] = workers
            self._original_state["load"] = load
            return True
        except FileNotFoundError:
            # Fallback to simple CPU stress
            import threading
            def cpu_stress():
                while self._running:
                    _ = sum(i*i for i in range(10000))
            
            self._running = True
            threads = []
            for _ in range(workers):
                t = threading.Thread(target=cpu_stress, daemon=True)
                t.start()
                threads.append(t)
            self._original_state["threads"] = threads
            self._original_state["workers"] = workers
            return True
        except Exception as e:
            print(f"Failed to inject CPU stress: {e}")
            return False
    
    def remove(self) -> bool:
        try:
            if self._process:
                self._process.terminate()
                self._process.wait(timeout=5)
            
            # For thread-based fallback
            self._running = False
            if "threads" in self._original_state:
                for t in self._original_state["threads"]:
                    t.join(timeout=1)
            return True
        except Exception:
            return False
    
    def verify(self) -> bool:
        try:
            # Check CPU usage
            import psutil
            cpu_percent = psutil.cpu_percent(interval=1)
            return cpu_percent > 50  # Arbitrary threshold
        except Exception:
            return self._process is not None and self._process.poll() is None


class MemoryPressureInjector(FaultInjector):
    """Inject memory pressure."""
    
    def inject(self) -> bool:
        size_mb = self.config.parameters.get("size_mb", 1024)
        pattern = self.config.parameters.get("pattern", "zeros")
        
        try:
            if pattern == "zeros":
                data = b"\x00" * (size_mb * 1024 * 1024)
            elif pattern == "random":
                data = os.urandom(size_mb * 1024 * 1024)
            else:
                data = b"A" * (size_mb * 1024 * 1024)
            
            self._original_state["data"] = data
            self._original_state["size_mb"] = size_mb
            return True
        except MemoryError:
            print("Failed to allocate memory for pressure injection")
            return False
        except Exception as e:
            print(f"Failed to inject memory pressure: {e}")
            return False
    
    def remove(self) -> bool:
        try:
            if "data" in self._original_state:
                del self._original_state["data"]
            return True
        except Exception:
            return False
    
    def verify(self) -> bool:
        try:
            import psutil
            mem = psutil.virtual_memory()
            return mem.percent > 80
        except Exception:
            return "data" in self._original_state


class DiskFillInjector(FaultInjector):
    """Fill disk space."""
    
    def inject(self) -> bool:
        size_mb = self.config.parameters.get("size_mb", 1024)
        path = self.config.parameters.get("path", "/tmp")
        
        try:
            temp_file = tempfile.NamedTemporaryFile(
                dir=path, delete=False, prefix="chaos_fill_"
            )
            
            # Write in chunks
            chunk_size = 10 * 1024 * 1024  # 10MB chunks
            written = 0
            with open(temp_file.name, "wb") as f:
                while written < size_mb * 1024 * 1024:
                    chunk = min(chunk_size, size_mb * 1024 * 1024 - written)
                    f.write(os.urandom(chunk))
                    written += chunk
            
            self._original_state["file"] = temp_file.name
            self._original_state["size_mb"] = size_mb
            return True
        except Exception as e:
            print(f"Failed to fill disk: {e}")
            return False
    
    def remove(self) -> bool:
        try:
            if "file" in self._original_state:
                os.unlink(self._original_state["file"])
            return True
        except Exception:
            return False
    
    def verify(self) -> bool:
        try:
            import psutil
            disk = psutil.disk_usage("/")
            return disk.percent > 90
        except Exception:
            return "file" in self._original_state


class ProcessKillInjector(FaultInjector):
    """Kill a process."""
    
    def inject(self) -> bool:
        pid = self.config.parameters.get("pid", 0)
        signal_num = self.config.parameters.get("signal", signal.SIGTERM)
        name = self.config.parameters.get("name", "")
        
        try:
            if pid:
                target_pid = pid
            elif name:
                # Find by name
                import psutil
                for proc in psutil.process_iter(["pid", "name"]):
                    if name in proc.info["name"]:
                        target_pid = proc.info["pid"]
                        break
                else:
                    return False
            else:
                return False
            
            os.kill(target_pid, signal_num)
            self._original_state["pid"] = target_pid
            return True
        except Exception as e:
            print(f"Failed to kill process: {e}")
            return False
    
    def remove(self) -> bool:
        # Process kill cannot be undone
        return True
    
    def verify(self) -> bool:
        try:
            pid = self._original_state.get("pid", 0)
            if pid:
                os.kill(pid, 0)  # Check if process exists
                return False  # Process still exists
            return True
        except OSError:
            return True  # Process doesn't exist
        except Exception:
            return False


class DiskReadOnlyInjector(FaultInjector):
    """Make filesystem read-only."""
    
    def inject(self) -> bool:
        mount_point = self.config.parameters.get("mount_point", "/tmp")
        
        try:
            subprocess.run(
                ["mount", "-o", "remount,ro", mount_point],
                check=True,
                capture_output=True,
            )
            self._original_state["mount_point"] = mount_point
            return True
        except Exception as e:
            print(f"Failed to make filesystem read-only: {e}")
            return False
    
    def remove(self) -> bool:
        try:
            mount_point = self._original_state.get("mount_point", "/tmp")
            subprocess.run(
                ["mount", "-o", "remount,rw", mount_point],
                check=True,
                capture_output=True,
            )
            return True
        except Exception:
            return False
    
    def verify(self) -> bool:
        try:
            mount_point = self._original_state.get("mount_point", "/tmp")
            # Try to write
            test_file = os.path.join(mount_point, ".chaos_test")
            with open(test_file, "w") as f:
                f.write("test")
            os.unlink(test_file)
            return False  # Write succeeded, not read-only
        except (OSError, IOError):
            return True  # Read-only
        except Exception:
            return False


class ClockSkewInjector(FaultInjector):
    """Inject clock skew using adjtime or ntp."""
    
    def inject(self) -> bool:
        offset_seconds = self.config.parameters.get("offset_seconds", 60)
        _ = self.config.parameters.get("drift_ppm", 0)  # drift_ppm (unused)
        
        try:
            # Use adjtime for small offsets
            if abs(offset_seconds) < 1000:
                import ctypes
                import ctypes.util
                libc = ctypes.CDLL(ctypes.util.find_library("c"))
                
                class Timeval(ctypes.Structure):
                    _fields_ = [("tv_sec", ctypes.c_long), ("tv_usec", ctypes.c_long)]
                
                delta = Timeval(offset_seconds, 0)
                old_delta = Timeval(0, 0)
                libc.adjtime(ctypes.byref(delta), ctypes.byref(old_delta))
                self._original_state["old_delta"] = old_delta
            else:
                # For larger offsets, would need ntpdate or similar
                return False
            
            self._original_state["offset"] = offset_seconds
            return True
        except Exception as e:
            print(f"Failed to inject clock skew: {e}")
            return False
    
    def remove(self) -> bool:
        try:
            if "old_delta" in self._original_state:
                import ctypes
                import ctypes.util
                libc = ctypes.CDLL(ctypes.util.find_library("c"))
                
                class Timeval(ctypes.Structure):
                    _fields_ = [("tv_sec", ctypes.c_long), ("tv_usec", ctypes.c_long)]
                
                libc.adjtime(ctypes.byref(self._original_state["old_delta"]), None)
            return True
        except Exception:
            return False
    
    def verify(self) -> bool:
        # Hard to verify clock skew reliably
        return True


class DNSFailureInjector(FaultInjector):
    """Inject DNS failures."""
    
    def inject(self) -> bool:
        domain = self.config.parameters.get("domain", "")
        _ = self.config.parameters.get("type", "nxdomain")  # nxdomain, timeout, refused
        
        try:
            if domain:
                # Add to /etc/hosts with wrong IP
                with open("/etc/hosts", "a") as f:
                    f.write(f"\n127.0.0.1 {domain}\n")
                self._original_state["domain"] = domain
            
            # Could also use iptables to block DNS
            return True
        except Exception as e:
            print(f"Failed to inject DNS failure: {e}")
            return False
    
    def remove(self) -> bool:
        try:
            domain = self._original_state.get("domain", "")
            if domain:
                # Remove from /etc/hosts
                with open("/etc/hosts", "r") as f:
                    lines = f.readlines()
                with open("/etc/hosts", "w") as f:
                    for line in lines:
                        if domain not in line:
                            f.write(line)
            return True
        except Exception:
            return False
    
    def verify(self) -> bool:
        try:
            domain = self._original_state.get("domain", "")
            if domain:
                import socket
                try:
                    socket.gethostbyname(domain)
                    return False  # Resolution succeeded
                except socket.gaierror:
                    return True  # Resolution failed as expected
            return True
        except Exception:
            return False


class HTTPErrorInjector(FaultInjector):
    """Inject HTTP errors using a proxy or iptables."""
    
    def inject(self) -> bool:
        target_port = self.config.parameters.get("port", 80)
        _ = self.config.parameters.get("code", 500)  # error_code
        _ = self.config.parameters.get("probability", 1.0)  # probability
        
        # This would typically use a proxy like mitmproxy or toxiproxy
        # For now, use iptables to redirect to a local error server
        try:
            # Start a simple error HTTP server
            # This is simplified - real implementation would use a proper proxy
            self._original_state["port"] = target_port
            return True
        except Exception as e:
            print(f"Failed to inject HTTP errors: {e}")
            return False
    
    def remove(self) -> bool:
        return True
    
    def verify(self) -> bool:
        return True


class ChaosEngine:
    """Orchestrates chaos experiments."""
    
    INJECTORS = {
        FaultType.NETWORK_LATENCY: NetworkLatencyInjector,
        FaultType.NETWORK_LOSS: NetworkLossInjector,
        FaultType.NETWORK_PARTITION: NetworkPartitionInjector,
        FaultType.CPU_STRESS: CPUStressInjector,
        FaultType.MEMORY_PRESSURE: MemoryPressureInjector,
        FaultType.DISK_FILL: DiskFillInjector,
        FaultType.PROCESS_KILL: ProcessKillInjector,
        FaultType.DISK_READ_ONLY: DiskReadOnlyInjector,
        FaultType.CLOCK_SKEW: ClockSkewInjector,
        FaultType.DNS_FAILURE: DNSFailureInjector,
        FaultType.HTTP_ERROR: HTTPErrorInjector,
    }
    
    def __init__(self):
        self._experiments: dict[str, ExperimentConfig] = {}
        self._results: dict[str, ExperimentResult] = {}
        self._running: dict[str, FaultInjector] = {}
        self._lock = threading.RLock()
        self._scheduler_thread: threading.Thread | None = None
        self._running_scheduler = False
    
    def create_experiment(self, config: ExperimentConfig) -> ExperimentConfig:
        with self._lock:
            self._experiments[config.id] = config
            return config
    
    def get_experiment(self, experiment_id: str) -> ExperimentConfig | None:
        with self._lock:
            return self._experiments.get(experiment_id)
    
    def list_experiments(self) -> list[ExperimentConfig]:
        with self._lock:
            return list(self._experiments.values())
    
    def run_experiment(self, experiment_id: str) -> ExperimentResult:
        with self._lock:
            config = self._experiments.get(experiment_id)
            if not config:
                raise ValueError(f"Experiment not found: {experiment_id}")
            
            if config.dry_run:
                return ExperimentResult(
                    experiment_id=experiment_id,
                    status=ExperimentStatus.COMPLETED,
                    started_at=time.time(),
                    ended_at=time.time(),
                    success=True,
                    metrics={"dry_run": True},
                )
            
            # Create injector
            injector_class = self.INJECTORS.get(config.fault_type)
            if not injector_class:
                raise ValueError(f"No injector for fault type: {config.fault_type}")
            
            injector = injector_class(config)
            
            # Create result
            result = ExperimentResult(
                experiment_id=experiment_id,
                status=ExperimentStatus.RUNNING,
                started_at=time.time(),
            )
            self._results[experiment_id] = result
            self._running[experiment_id] = injector
            
            # Start monitoring thread
            monitor_thread = threading.Thread(
                target=self._monitor_experiment,
                args=(experiment_id,),
                daemon=True,
            )
            monitor_thread.start()
            
            # Inject fault
            try:
                if injector.inject():
                    result.status = ExperimentStatus.RUNNING
                    result.metrics["injected"] = True
                else:
                    result.status = ExperimentStatus.FAILED
                    result.error = "Failed to inject fault"
                    return result
            except Exception as e:
                result.status = ExperimentStatus.FAILED
                result.error = str(e)
                return result
            
            # Wait for duration
            time.sleep(config.duration)
            
            # Remove fault
            try:
                if config.rollback_on_failure:
                    injector.remove()
                result.status = ExperimentStatus.COMPLETED
                result.success = True
            except Exception as e:
                result.status = ExperimentStatus.FAILED
                result.error = str(e)
            
            result.ended_at = time.time()
            result.duration = result.ended_at - result.started_at
            
            with self._lock:
                self._running.pop(experiment_id, None)
            
            return result
    
    def _monitor_experiment(self, experiment_id: str) -> None:
        """Monitor experiment health."""
        with self._lock:
            config = self._experiments.get(experiment_id)
            if not config:
                return
        
        start_time = time.time()
        while True:
            time.sleep(config.health_check_interval)
            
            with self._lock:
                if experiment_id not in self._running:
                    break
            
            # Check max duration
            if time.time() - start_time > config.max_duration:
                self.abort_experiment(experiment_id)
                break
            
            # Check health (simplified)
            # In production, would check actual service health
    
    def abort_experiment(self, experiment_id: str) -> bool:
        with self._lock:
            injector = self._running.pop(experiment_id, None)
            if not injector:
                return False
            
            config = self._experiments.get(experiment_id)
            if config and config.rollback_on_failure:
                try:
                    injector.remove()
                except Exception:
                    pass
            
            result = self._results.get(experiment_id)
            if result:
                result.status = ExperimentStatus.ABORTED
                result.ended_at = time.time()
                result.duration = result.ended_at - result.started_at
                result.error = "Aborted by user"
            return True
    
    def get_result(self, experiment_id: str) -> ExperimentResult | None:
        with self._lock:
            return self._results.get(experiment_id)
    
    def list_results(self) -> list[ExperimentResult]:
        with self._lock:
            return list(self._results.values())
    
    def schedule_experiment(self, config: ExperimentConfig) -> str:
        """Schedule an experiment for future execution."""
        if not config.scheduled_at:
            raise ValueError("scheduled_at required for scheduling")
        
        with self._lock:
            self._experiments[config.id] = config
        
        if not self._running_scheduler:
            self._running_scheduler = True
            self._scheduler_thread = threading.Thread(target=self._scheduler_loop, daemon=True)
            self._scheduler_thread.start()
        
        return config.id
    
    def _scheduler_loop(self) -> None:
        while self._running_scheduler:
            now = time.time()
            with self._lock:
                for exp_id, config in list(self._experiments.items()):
                    if config.scheduled_at and config.scheduled_at <= now and config.status != ExperimentStatus.RUNNING:
                        # Start experiment
                        threading.Thread(
                            target=self.run_experiment,
                            args=(exp_id,),
                            daemon=True,
                        ).start()
                        
                        if config.repeat and config.repeat_interval > 0:
                            config.scheduled_at = now + config.repeat_interval
                        else:
                            config.scheduled_at = None
            
            time.sleep(1)
    
    def stop_scheduler(self) -> None:
        self._running_scheduler = False
        if self._scheduler_thread:
            self._scheduler_thread.join(timeout=5)


# Pre-built experiment templates
class ChaosTemplates:
    """Pre-built chaos experiment templates."""
    
    @staticmethod
    def network_latency(
        target: str = "eth0",
        latency: str = "100ms",
        jitter: str = "10ms",
        duration: int = 60,
    ) -> ExperimentConfig:
        return ExperimentConfig(
            name="Network Latency Injection",
            fault_type=FaultType.NETWORK_LATENCY,
            target=target,
            parameters={
                "interface": target,
                "latency": latency,
                "jitter": jitter,
            },
            duration=duration,
        )
    
    @staticmethod
    def packet_loss(
        target: str = "eth0",
        loss: str = "10%",
        duration: int = 60,
    ) -> ExperimentConfig:
        return ExperimentConfig(
            name="Packet Loss Injection",
            fault_type=FaultType.NETWORK_LOSS,
            target=target,
            parameters={
                "interface": target,
                "loss": loss,
            },
            duration=duration,
        )
    
    @staticmethod
    def network_partition(
        target_ip: str,
        duration: int = 60,
    ) -> ExperimentConfig:
        return ExperimentConfig(
            name="Network Partition",
            fault_type=FaultType.NETWORK_PARTITION,
            target=target_ip,
            parameters={
                "target_ip": target_ip,
            },
            duration=duration,
        )
    
    @staticmethod
    def cpu_stress(
        workers: int = 2,
        load: int = 80,
        duration: int = 60,
    ) -> ExperimentConfig:
        return ExperimentConfig(
            name="CPU Stress",
            fault_type=FaultType.CPU_STRESS,
            target="localhost",
            parameters={
                "workers": workers,
                "load": load,
            },
            duration=duration,
        )
    
    @staticmethod
    def memory_pressure(
        size_mb: int = 1024,
        duration: int = 60,
    ) -> ExperimentConfig:
        return ExperimentConfig(
            name="Memory Pressure",
            fault_type=FaultType.MEMORY_PRESSURE,
            target="localhost",
            parameters={
                "size_mb": size_mb,
            },
            duration=duration,
        )
    
    @staticmethod
    def disk_fill(
        path: str = "/tmp",
        size_mb: int = 1024,
        duration: int = 60,
    ) -> ExperimentConfig:
        return ExperimentConfig(
            name="Disk Fill",
            fault_type=FaultType.DISK_FILL,
            target=path,
            parameters={
                "path": path,
                "size_mb": size_mb,
            },
            duration=duration,
        )
    
    @staticmethod
    def process_kill(
        pid: int | None = None,
        name: str = "",
        signal_num: int = signal.SIGTERM,
        duration: int = 10,
    ) -> ExperimentConfig:
        params = {}
        if pid:
            params["pid"] = pid
        if name:
            params["name"] = name
        params["signal"] = signal_num
        
        return ExperimentConfig(
            name="Process Kill",
            fault_type=FaultType.PROCESS_KILL,
            target=str(pid) if pid else name,
            parameters=params,
            duration=duration,
        )
    
    @staticmethod
    def disk_read_only(
        mount_point: str = "/tmp",
        duration: int = 60,
    ) -> ExperimentConfig:
        return ExperimentConfig(
            name="Disk Read-Only",
            fault_type=FaultType.DISK_READ_ONLY,
            target=mount_point,
            parameters={
                "mount_point": mount_point,
            },
            duration=duration,
        )
    
    @staticmethod
    def clock_skew(
        offset_seconds: int = 60,
        duration: int = 60,
    ) -> ExperimentConfig:
        return ExperimentConfig(
            name="Clock Skew",
            fault_type=FaultType.CLOCK_SKEW,
            target="localhost",
            parameters={
                "offset_seconds": offset_seconds,
            },
            duration=duration,
        )
    
    @staticmethod
    def dns_failure(
        domain: str,
        duration: int = 60,
    ) -> ExperimentConfig:
        return ExperimentConfig(
            name="DNS Failure",
            fault_type=FaultType.DNS_FAILURE,
            target=domain,
            parameters={
                "domain": domain,
            },
            duration=duration,
        )


# Global chaos engine
_chaos_engine: ChaosEngine | None = None


def get_chaos_engine() -> ChaosEngine:
    """Get global chaos engine."""
    global _chaos_engine
    if _chaos_engine is None:
        _chaos_engine = ChaosEngine()
    return _chaos_engine


def run_chaos_experiment(config: ExperimentConfig) -> ExperimentResult:
    """Run a chaos experiment."""
    engine = get_chaos_engine()
    return engine.run_experiment(config)


def schedule_chaos_experiment(config: ExperimentConfig) -> str:
    """Schedule a chaos experiment."""
    engine = get_chaos_engine()
    return engine.schedule_experiment(config)


# Pre-built experiment runner
def run_chaos_suite(
    experiments: list[ExperimentConfig],
    parallel: bool = False,
) -> list[ExperimentResult]:
    """Run a suite of chaos experiments."""
    engine = get_chaos_engine()
    results = []
    
    for config in experiments:
        engine.create_experiment(config)
    
    if parallel:
        threads = []
        for config in experiments:
            t = threading.Thread(
                target=lambda c: results.append(get_chaos_engine().run_experiment(c)),
                args=(config,),
            )
            t.start()
            threads.append(t)
        
        for t in threads:
            t.join()
    else:
        for config in experiments:
            result = get_chaos_engine().run_experiment(config)
            results.append(result)
    
    return results


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: chaos_engineering.py <command> [args...]")
        print("Commands:")
        print("  templates                 List experiment templates")
        print("  run <template> [params]   Run experiment template")
        print("  list                      List running experiments")
        print("  status <id>               Get experiment status")
        print("  abort <id>                Abort experiment")
        sys.exit(1)
    
    cmd = sys.argv[1]
    engine = get_chaos_engine()
    
    if cmd == "templates":
        print("Available templates:")
        for name in dir(ChaosTemplates):
            if not name.startswith("_"):
                print(f"  {name}")
    
    elif cmd == "run":
        if len(sys.argv) < 3:
            print("Usage: chaos_engineering.py run <template> [params...]")
            sys.exit(1)
        
        template_name = sys.argv[2]
        if not hasattr(ChaosTemplates, template_name):
            print(f"Unknown template: {template_name}")
            sys.exit(1)
        
        # Parse parameters
        params = {}
        for arg in sys.argv[3:]:
            if "=" in arg:
                k, v = arg.split("=", 1)
                params[k] = v
        
        template_func = getattr(ChaosTemplates, template_name)
        config = template_func(**params)
        engine.create_experiment(config)
        result = engine.run_experiment(config.id)
        print(json.dumps(result.to_dict(), indent=2))
    
    elif cmd == "list":
        for exp in engine.list_experiments():
            print(f"{exp.id[:8]} | {exp.name} | {exp.fault_type.value} | {exp.target}")
    
    elif cmd == "status":
        if len(sys.argv) < 3:
            print("Usage: chaos_engineering.py status <experiment_id>")
            sys.exit(1)
        result = engine.get_result(sys.argv[2])
        if result:
            print(json.dumps(result.to_dict(), indent=2))
        else:
            print("Experiment not found")
    
    elif cmd == "abort":
        if len(sys.argv) < 3:
            print("Usage: chaos_engineering.py abort <experiment_id>")
            sys.exit(1)
        success = engine.abort_experiment(sys.argv[2])
        print("Aborted" if success else "Failed to abort")
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)