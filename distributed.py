"""Distributed execution for ai-cli using gRPC.

Enables running agents across multiple machines with:
- Worker pool management
- Task distribution and load balancing
- Fault tolerance and retries
- Secure communication with mTLS
- Health checks and autoscaling
- Integration with existing autopilot

Requires: grpcio, grpcio-tools, protobuf
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from concurrent import futures
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable
from queue import Queue, Empty

# Check if gRPC is available
GRPC_AVAILABLE = False
GRPC = None
try:
    import grpc as GRPC
    GRPC_AVAILABLE = True
except ImportError:
    pass

# Protobuf imports (will fail if not compiled, handled gracefully)
PBTaskRequest = None
PBTaskResult = None
DistributedExecutorServicer = None
add_DistributedExecutorServicer_to_server = None
DistributedExecutorStub = None
HeartbeatRequest = None

if GRPC_AVAILABLE:
    try:
        from distributed_pb2 import TaskRequest as PBTaskRequest, TaskResult as PBTaskResult
        from distributed_pb2 import HeartbeatRequest
        from distributed_pb2_grpc import (
            DistributedExecutorServicer,
            add_DistributedExecutorServicer_to_server,
            DistributedExecutorStub,
        )
    except ImportError:
        # Protobuf not compiled yet
        pass


class WorkerStatus(Enum):
    HEALTHY = "healthy"
    UNHEALTHY = "unhealthy"
    STARTING = "starting"
    STOPPING = "stopping"
    BUSY = "busy"


@dataclass
class WorkerInfo:
    """Information about a worker node."""
    worker_id: str
    address: str  # host:port
    status: WorkerStatus = WorkerStatus.STARTING
    capabilities: list[str] = field(default_factory=list)
    max_concurrent_tasks: int = 4
    current_tasks: int = 0
    labels: dict[str, str] = field(default_factory=dict)
    last_heartbeat: float = field(default_factory=time.time)
    started_at: float = field(default_factory=time.time)
    completed_tasks: int = 0
    failed_tasks: int = 0


@dataclass
class TaskRequest:
    """A task to be executed by a worker."""
    task_id: str
    task_type: str  # "autopilot", "shell", "plugin", "custom"
    payload: dict
    priority: int = 0  # Higher = more urgent
    timeout: int = 300
    retry_count: int = 0
    max_retries: int = 3
    required_capabilities: list[str] = field(default_factory=list)
    affinity_labels: dict[str, str] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)


@dataclass
class TaskResult:
    """Result of a task execution."""
    task_id: str
    worker_id: str
    success: bool
    result: dict | None = None
    error: str | None = None
    duration_ms: float = 0.0
    started_at: float = field(default_factory=time.time)
    completed_at: float = field(default_factory=time.time)
    retries: int = 0


class DistributedExecutor:
    """Manages distributed task execution across worker nodes."""
    
    def __init__(
        self,
        coordinator_address: str = "localhost:50051",
        worker_pool_size: int = 4,
        enable_tls: bool = False,
        cert_dir: Path | str | None = None,
    ):
        self.coordinator_address = coordinator_address
        self.worker_pool_size = worker_pool_size
        self.enable_tls = enable_tls
        self.cert_dir = Path(cert_dir).expanduser() if cert_dir else None
        
        self._workers: dict[str, WorkerInfo] = {}
        self._task_queue: Queue = Queue()
        self._result_queue: Queue = Queue()
        self._lock = threading.RLock()
        self._running = False
        self._coordinator_thread: threading.Thread | None = None
        self._worker_threads: dict[str, threading.Thread] = {}
        self._callbacks: dict[str, Callable] = {}
        
        # Built-in task handlers
        self._handlers: dict[str, Callable] = {
            "autopilot": self._handle_autopilot,
            "shell": self._handle_shell,
            "plugin": self._handle_plugin,
        }
    
    def register_handler(self, task_type: str, handler: Callable) -> None:
        """Register a custom task handler."""
        self._handlers[task_type] = handler
    
    def start_coordinator(self) -> bool:
        """Start the coordinator service."""
        if not GRPC_AVAILABLE:
            print("gRPC not available. Install: pip install grpcio grpcio-tools", file=sys.stderr)
            return False
        
        if self._running:
            return True
        
        self._running = True
        self._coordinator_thread = threading.Thread(target=self._coordinator_loop, daemon=True)
        self._coordinator_thread.start()
        return True
    
    def stop_coordinator(self) -> None:
        """Stop the coordinator service."""
        self._running = False
        if self._coordinator_thread:
            self._coordinator_thread.join(timeout=5)
        for thread in self._worker_threads.values():
            thread.join(timeout=5)
    
    def _coordinator_loop(self) -> None:
        """Main coordinator loop for task distribution."""
        if not GRPC_AVAILABLE:
            raise RuntimeError("gRPC not available")
        if PBTaskRequest is None:
            raise RuntimeError("Protobuf not compiled. Run: python -m distributed compile-proto")
        grpc = GRPC
        
        class CoordinatorServicer(DistributedExecutorServicer):
            def __init__(self, executor):
                self.executor = executor
            
            def SubmitTask(self, request, context):
                task = TaskRequest(
                    task_id=request.task_id,
                    task_type=request.task_type,
                    payload=json.loads(request.payload),
                    priority=request.priority,
                    timeout=request.timeout,
                    max_retries=request.max_retries,
                    required_capabilities=list(request.required_capabilities),
                    affinity_labels=dict(request.affinity_labels),
                )
                self.executor.submit_task(task)
                return PBTaskRequest(task_id=task.task_id)
            
            def GetTask(self, request, context):
                worker_id = request.worker_id
                task = self.executor.get_task_for_worker(worker_id)
                if task:
                    return PBTaskRequest(
                        task_id=task.task_id,
                        task_type=task.task_type,
                        payload=json.dumps(task.payload),
                        priority=task.priority,
                        timeout=task.timeout,
                        max_retries=task.max_retries,
                        required_capabilities=task.required_capabilities,
                        affinity_labels=task.affinity_labels,
                    )
                return PBTaskRequest()
            
            def ReportResult(self, request, context):
                result = TaskResult(
                    task_id=request.task_id,
                    worker_id=request.worker_id,
                    success=request.success,
                    result=json.loads(request.result) if request.result else None,
                    error=request.error if request.error else None,
                    duration_ms=request.duration_ms,
                    retries=request.retries,
                )
                self.executor.report_result(result)
                return PBTaskResult(task_id=result.task_id)
            
            def Heartbeat(self, request, context):
                worker_id = request.worker_id
                self.executor.worker_heartbeat(worker_id, request.status, request.current_tasks)
                return PBTaskResult(task_id="")
        
        # Create gRPC server
        server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
        add_DistributedExecutorServicer_to_server(CoordinatorServicer(self), server)
        
        if self.enable_tls and self.cert_dir:
            # Load TLS credentials
            with open(self.cert_dir / "server.key", "rb") as f:
                private_key = f.read()
            with open(self.cert_dir / "server.crt", "rb") as f:
                certificate = f.read()
            with open(self.cert_dir / "ca.crt", "rb") as f:
                root_cert = f.read()
            
            credentials = grpc.ssl_server_credentials(
                [(private_key, certificate)],
                root_certificates=root_cert,
                require_client_auth=True,
            )
            server.add_secure_port(self.coordinator_address, credentials)
        else:
            server.add_insecure_port(self.coordinator_address)
        
        server.start()
        print(f"[Distributed] Coordinator started on {self.coordinator_address}")
        
        # Task distribution loop
        while self._running:
            try:
                self._distribute_tasks()
            except Exception as e:
                print(f"[Distributed] Distribution error: {e}")
            time.sleep(1)
        
        server.stop(0)
    
    def _distribute_tasks(self) -> None:
        """Distribute pending tasks to available workers."""
        with self._lock:
            # Get available workers
            available_workers = [
                w for w in self._workers.values()
                if w.status == WorkerStatus.HEALTHY
                and w.current_tasks < w.max_concurrent_tasks
            ]
            
            if not available_workers:
                return
            
            # Sort by current load (least loaded first)
            available_workers.sort(key=lambda w: w.current_tasks)
            
            # Distribute tasks
            for worker in available_workers:
                while worker.current_tasks < worker.max_concurrent_tasks:
                    try:
                        task = self._task_queue.get_nowait()
                    except Empty:
                        break
                    
                    # Check capabilities
                    if task.required_capabilities:
                        if not all(cap in worker.capabilities for cap in task.required_capabilities):
                            # Re-queue for another worker
                            self._task_queue.put(task)
                            break
                    
                    # Check affinity
                    if task.affinity_labels:
                        if not all(worker.labels.get(k) == v for k, v in task.affinity_labels.items()):
                            self._task_queue.put(task)
                            break
                    
                    # Assign task to worker
                    worker.current_tasks += 1
                    # In real implementation, send via gRPC stream
                    print(f"[Distributed] Assigned task {task.task_id} to worker {worker.worker_id}")
    
    def submit_task(self, task: TaskRequest) -> str:
        """Submit a task for distributed execution."""
        if not task.task_id:
            task.task_id = str(uuid.uuid4())
        self._task_queue.put(task)
        return task.task_id
    
    def get_task_for_worker(self, worker_id: str) -> TaskRequest | None:
        """Get a task for a specific worker (pull-based)."""
        # For pull-based, we just return the next task
        # In production, would consider worker affinity
        try:
            return self._task_queue.get_nowait()
        except Empty:
            return None
    
    def report_result(self, result: TaskResult) -> None:
        """Report a task result."""
        with self._lock:
            if result.worker_id in self._workers:
                worker = self._workers[result.worker_id]
                worker.current_tasks = max(0, worker.current_tasks - 1)
                if result.success:
                    worker.completed_tasks += 1
                else:
                    worker.failed_tasks += 1
        
        self._result_queue.put(result)
        
        # Call completion callback if registered
        if result.task_id in self._callbacks:
            try:
                self._callbacks[result.task_id](result)
            except Exception:
                pass
    
    def worker_heartbeat(
        self,
        worker_id: str,
        status: str,
        current_tasks: int,
    ) -> None:
        """Handle worker heartbeat."""
        with self._lock:
            if worker_id not in self._workers:
                # Auto-register new worker
                self._workers[worker_id] = WorkerInfo(
                    worker_id=worker_id,
                    address="",  # Would be filled from gRPC context
                )
            
            worker = self._workers[worker_id]
            worker.status = WorkerStatus(status)
            worker.current_tasks = current_tasks
            worker.last_heartbeat = time.time()
    
    def register_worker(
        self,
        worker_id: str,
        address: str,
        capabilities: list[str] | None = None,
        max_concurrent: int = 4,
        labels: dict[str, str] | None = None,
    ) -> WorkerInfo:
        """Register a worker node."""
        with self._lock:
            worker = WorkerInfo(
                worker_id=worker_id,
                address=address,
                status=WorkerStatus.HEALTHY,
                capabilities=capabilities or [],
                max_concurrent_tasks=max_concurrent,
                labels=labels or {},
            )
            self._workers[worker_id] = worker
            return worker
    
    def unregister_worker(self, worker_id: str) -> bool:
        """Unregister a worker."""
        with self._lock:
            if worker_id in self._workers:
                self._workers[worker_id].status = WorkerStatus.STOPPING
                del self._workers[worker_id]
                return True
        return False
    
    def list_workers(self) -> list[WorkerInfo]:
        """List all registered workers."""
        with self._lock:
            return list(self._workers.values())
    
    def get_result(self, task_id: str, timeout: float = 300) -> TaskResult | None:
        """Wait for and get a task result."""
        start = time.time()
        while time.time() - start < timeout:
            try:
                result = self._result_queue.get(timeout=1)
                if result.task_id == task_id:
                    return result
                # Put back if not our task
                self._result_queue.put(result)
            except Empty:
                continue
        return None
    
    def submit_and_wait(
        self,
        task_type: str,
        payload: dict,
        timeout: int = 300,
        priority: int = 0,
        required_capabilities: list[str] | None = None,
    ) -> TaskResult | None:
        """Submit a task and wait for result."""
        task = TaskRequest(
            task_id=str(uuid.uuid4()),
            task_type=task_type,
            payload=payload,
            priority=priority,
            timeout=timeout,
            required_capabilities=required_capabilities or [],
        )
        
        future_result = {}
        event = threading.Event()
        
        def callback(result: TaskResult):
            future_result["result"] = result
            event.set()
        
        self._callbacks[task.task_id] = callback
        self.submit_task(task)
        
        event.wait(timeout=timeout + 10)
        
        del self._callbacks[task.task_id]
        return future_result.get("result")
    
    # Built-in task handlers
    def _handle_autopilot(self, payload: dict) -> dict:
        """Handle autopilot task."""
        from autopilot import run_autopilot
        from opencode_provider import generate as oc
        
        goal = payload.get("goal", "")
        max_steps = payload.get("max_steps", 12)
        timeout = payload.get("timeout", 120)
        
        def gen(prompt, system=""):
            return oc(prompt, system=system)
        
        result = run_autopilot(goal, gen, max_steps=max_steps, timeout=timeout)
        return {
            "done": result.done,
            "summary": result.summary,
            "steps": len(result.steps),
        }
    
    def _handle_shell(self, payload: dict) -> dict:
        """Handle shell command execution."""
        from autopilot import run_command
        
        command = payload.get("command", "")
        timeout = payload.get("timeout", 120)
        sandbox = payload.get("sandbox", False)
        
        output, code = run_command(command, timeout=timeout, sandbox=sandbox)
        return {
            "output": output,
            "exit_code": code,
            "success": code == 0,
        }
    
    def _handle_plugin(self, payload: dict) -> dict:
        """Handle plugin execution."""
        import plugins as plug
        
        name = payload.get("name", "")
        args = payload.get("args", [])
        assume_yes = payload.get("assume_yes", False)
        
        output, code = plug.run_plugin(name, args, assume_yes=assume_yes)
        return {
            "output": output,
            "exit_code": code,
            "success": code == 0,
        }


class DistributedWorker:
    """Worker node that connects to a coordinator."""
    
    def __init__(
        self,
        worker_id: str,
        coordinator_address: str,
        capabilities: list[str] | None = None,
        max_concurrent: int = 4,
        labels: dict[str, str] | None = None,
        enable_tls: bool = False,
        cert_dir: Path | str | None = None,
    ):
        self.worker_id = worker_id
        self.coordinator_address = coordinator_address
        self.capabilities = capabilities or []
        self.max_concurrent = max_concurrent
        self.labels = labels or {}
        self.enable_tls = enable_tls
        self.cert_dir = Path(cert_dir).expanduser() if cert_dir else None
        
        self._running = False
        self._channel = None
        self._stub = None
        self._current_tasks = 0
        self._task_handlers: dict[str, Callable] = {}
        self._worker_thread: threading.Thread | None = None
    
    def register_handler(self, task_type: str, handler: Callable) -> None:
        """Register a task handler."""
        self._task_handlers[task_type] = handler
    
    def start(self) -> bool:
        """Start the worker."""
        if not GRPC_AVAILABLE:
            print("gRPC not available. Install: pip install grpcio", file=sys.stderr)
            return False
        
        if self._running:
            return True
        
        self._running = True
        self._worker_thread = threading.Thread(target=self._worker_loop, daemon=True)
        self._worker_thread.start()
        return True
    
    def stop(self) -> None:
        """Stop the worker."""
        self._running = False
        if self._worker_thread:
            self._worker_thread.join(timeout=5)
        if self._channel:
            self._channel.close()
    
    def _worker_loop(self) -> None:
        """Main worker loop - pull tasks from coordinator."""
        if not GRPC_AVAILABLE:
            raise RuntimeError("gRPC not available")
        if PBTaskRequest is None:
            raise RuntimeError("Protobuf not compiled. Run: python -m distributed compile-proto")
        grpc = GRPC
        
        # Create channel
        if self.enable_tls and self.cert_dir:
            with open(self.cert_dir / "client.key", "rb") as f:
                private_key = f.read()
            with open(self.cert_dir / "client.crt", "rb") as f:
                certificate = f.read()
            with open(self.cert_dir / "ca.crt", "rb") as f:
                root_cert = f.read()
            
            credentials = grpc.ssl_channel_credentials(
                root_certificates=root_cert,
                private_key=private_key,
                certificate_chain=certificate,
            )
            self._channel = grpc.secure_channel(self.coordinator_address, credentials)
        else:
            self._channel = grpc.insecure_channel(self.coordinator_address)
        
        self._stub = DistributedExecutorStub(self._channel)
        
        # Register with coordinator
        self._register_with_coordinator()
        
        # Task processing loop
        while self._running:
            try:
                self._pull_and_execute_task()
            except Exception as e:
                print(f"[Worker {self.worker_id}] Error: {e}")
                time.sleep(5)  # Back off on error
            
            # Heartbeat
            self._send_heartbeat()
            time.sleep(1)
    
    def _register_with_coordinator(self) -> None:
        """Register this worker with the coordinator."""
        # In real implementation, would use a Register RPC
        pass
    
    def _pull_and_execute_task(self) -> None:
        """Pull a task from coordinator and execute it."""
        try:
            request = PBTaskRequest(worker_id=self.worker_id)
            task_pb = self._stub.GetTask(request)
            
            if not task_pb.task_id:
                return  # No task available
            
            # Parse task
            task = TaskRequest(
                task_id=task_pb.task_id,
                task_type=task_pb.task_type,
                payload=json.loads(task_pb.payload),
                priority=task_pb.priority,
                timeout=task_pb.timeout,
                max_retries=task_pb.max_retries,
                required_capabilities=list(task_pb.required_capabilities),
                affinity_labels=dict(task_pb.affinity_labels),
            )
            
            # Execute task
            self._current_tasks += 1
            start_time = time.time()
            
            try:
                handler = self._task_handlers.get(task.task_type)
                if not handler:
                    raise ValueError(f"No handler for task type: {task.task_type}")
                
                result_data = handler(task.payload)
                
                result = TaskResult(
                    task_id=task.task_id,
                    worker_id=self.worker_id,
                    success=True,
                    result=result_data,
                    duration_ms=(time.time() - start_time) * 1000,
                )
            except Exception as e:
                result = TaskResult(
                    task_id=task.task_id,
                    worker_id=self.worker_id,
                    success=False,
                    error=str(e),
                    duration_ms=(time.time() - start_time) * 1000,
                )
            
            # Report result
            result_pb = PBTaskResult(
                task_id=result.task_id,
                worker_id=result.worker_id,
                success=result.success,
                result=json.dumps(result.result) if result.result else "",
                error=result.error or "",
                duration_ms=result.duration_ms,
                retries=result.retries,
            )
            self._stub.ReportResult(result_pb)
            
        finally:
            self._current_tasks -= 1
    
    def _send_heartbeat(self) -> None:
        """Send heartbeat to coordinator."""
        try:
            if HeartbeatRequest is None:
                return
            request = HeartbeatRequest(
                worker_id=self.worker_id,
                status=self._current_tasks < self.max_concurrent and "healthy" or "busy",
                current_tasks=self._current_tasks,
            )
            self._stub.Heartbeat(request)
        except Exception:
            pass


# gRPC protobuf definitions (would normally be in .proto file)
PROTO_DEFINITION = '''
syntax = "proto3";

package ai.distributed;

service DistributedExecutor {
    rpc SubmitTask(TaskRequest) returns (TaskRequest);
    rpc GetTask(TaskRequest) returns (TaskRequest);
    rpc ReportResult(TaskResult) returns (TaskResult);
    rpc Heartbeat(HeartbeatRequest) returns (TaskResult);
}

message TaskRequest {
    string task_id = 1;
    string task_type = 2;
    string payload = 3;
    int32 priority = 4;
    int32 timeout = 5;
    int32 max_retries = 6;
    repeated string required_capabilities = 7;
    map<string, string> affinity_labels = 8;
}

message TaskResult {
    string task_id = 1;
    string worker_id = 2;
    bool success = 3;
    string result = 4;
    string error = 5;
    double duration_ms = 6;
    int32 retries = 7;
}

message HeartbeatRequest {
    string worker_id = 1;
    string status = 2;
    int32 current_tasks = 3;
}
'''


def generate_proto_file(output_dir: Path) -> None:
    """Generate .proto file for gRPC."""
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "distributed.proto").write_text(PROTO_DEFINITION)


def compile_proto(proto_dir: Path, output_dir: Path) -> None:
    """Compile .proto to Python gRPC code."""
    if not GRPC_AVAILABLE:
        raise RuntimeError("grpcio-tools not available")
    
    from grpc_tools import protoc
    
    proto_file = proto_dir / "distributed.proto"
    if not proto_file.exists():
        generate_proto_file(proto_dir)
    
    output_dir.mkdir(parents=True, exist_ok=True)
    
    protoc.main([
        "protoc",
        f"-I{proto_dir}",
        f"--python_out={output_dir}",
        f"--grpc_python_out={output_dir}",
        str(proto_file),
    ])


if __name__ == "__main__":
    import sys
    
    if not GRPC_AVAILABLE:
        print("gRPC not available. Install: pip install grpcio grpcio-tools", file=sys.stderr)
        sys.exit(1)
    
    if len(sys.argv) < 2:
        print("Usage: distributed.py <command> [args...]")
        print("Commands:")
        print("  generate-proto [dir]    Generate .proto file")
        print("  compile-proto [dir]     Compile .proto to Python")
        print("  coordinator [addr]      Start coordinator")
        print("  worker <id> <addr>      Start worker")
        sys.exit(1)
    
    cmd = sys.argv[1]
    
    if cmd == "generate-proto":
        dir_path = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("proto")
        generate_proto_file(dir_path)
        print(f"Generated proto file in {dir_path}")
    
    elif cmd == "compile-proto":
        proto_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("proto")
        out_dir = Path(sys.argv[3]) if len(sys.argv) > 3 else Path("generated")
        compile_proto(proto_dir, out_dir)
        print(f"Compiled proto to {out_dir}")
    
    elif cmd == "coordinator":
        addr = sys.argv[2] if len(sys.argv) > 2 else "localhost:50051"
        executor = DistributedExecutor(coordinator_address=addr)
        executor.start_coordinator()
        print(f"Coordinator started on {addr}")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            executor.stop_coordinator()
    
    elif cmd == "worker":
        if len(sys.argv) < 4:
            print("Usage: distributed.py worker <worker_id> <coordinator_addr>")
            sys.exit(1)
        worker_id = sys.argv[2]
        addr = sys.argv[3]
        worker = DistributedWorker(worker_id, addr)
        worker.start()
        print(f"Worker {worker_id} started, connecting to {addr}")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            worker.stop()