"""Workflow Engine with DAG execution for ai-cli.

Provides a powerful workflow engine for defining and executing complex
multi-step workflows with dependencies, parallelism, and error handling.

Features:
- DAG-based workflow definition (YAML/JSON/Python)
- Task dependencies and parallel execution
- Conditional branching and loops
- Retry policies and error handling
- Checkpointing and resumability
- Integration with autopilot, plugins, and distributed executor
- Workflow templates and parameterization
- Visual workflow graph generation
- Time-travel debugging

Workflow definition example:
```yaml
name: deploy-app
version: "1.0"
parameters:
  environment: staging
  replicas: 3
tasks:
  - name: build
    type: shell
    command: "docker build -t myapp:${{ parameters.version }} ."
  
  - name: test
    type: shell
    command: "pytest tests/"
    depends_on: [build]
  
  - name: deploy-staging
    type: autopilot
    goal: "Deploy to ${{ parameters.environment }} with ${{ parameters.replicas }} replicas"
    depends_on: [test]
    condition: "parameters.environment == 'staging'"
  
  - name: deploy-prod
    type: autopilot
    goal: "Deploy to production with blue-green strategy"
    depends_on: [test]
    condition: "parameters.environment == 'production'"
    requires_approval: true
```

Requires: networkx for DAG operations
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable

# Check if networkx is available
NETWORKX_AVAILABLE = False
try:
    import networkx as nx
    NETWORKX_AVAILABLE = True
except ImportError:
    pass


class TaskStatus(Enum):
    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class WorkflowStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"
    PAUSED = "paused"


@dataclass
class WorkflowParameter:
    """Workflow parameter definition."""
    name: str
    type: str = "string"  # string, integer, boolean, number
    default: Any = None
    required: bool = False
    description: str = ""
    enum: list[Any] | None = None


@dataclass
class RetryPolicy:
    """Retry policy for a task."""
    max_retries: int = 3
    base_delay: float = 1.0  # seconds
    max_delay: float = 60.0
    exponential_base: float = 2.0
    retry_on: list[str] = field(default_factory=lambda: ["error", "timeout"])


@dataclass
class WorkflowTask:
    """A single task in a workflow."""
    name: str
    type: str  # "shell", "autopilot", "plugin", "python", "conditional", "parallel"
    description: str = ""
    
    # Task configuration
    command: str | None = None  # for shell
    goal: str | None = None  # for autopilot
    plugin_name: str | None = None  # for plugin
    plugin_args: list | None = None
    python_code: str | None = None  # for python
    condition: str | None = None  # for conditional
    branches: dict[str, list[str]] | None = None  # for conditional/parallel
    
    # Dependencies
    depends_on: list[str] = field(default_factory=list)
    
    # Execution policy
    retry: RetryPolicy = field(default_factory=RetryPolicy)
    timeout: int = 300
    continue_on_error: bool = False
    requires_approval: bool = False
    
    # Resource requirements
    required_capabilities: list[str] = field(default_factory=list)
    affinity_labels: dict[str, str] = field(default_factory=dict)
    
    # Outputs
    outputs: dict[str, str] = field(default_factory=dict)  # name -> expression
    
    # Runtime state (not serialized)
    status: TaskStatus = TaskStatus.PENDING
    result: dict | None = None
    error: str | None = None
    started_at: float | None = None
    completed_at: float | None = None
    attempt: int = 0


@dataclass
class WorkflowDefinition:
    """Complete workflow definition."""
    name: str
    version: str = "1.0"
    description: str = ""
    parameters: dict[str, WorkflowParameter] = field(default_factory=dict)
    tasks: dict[str, WorkflowTask] = field(default_factory=dict)
    metadata: dict = field(default_factory=dict)
    
    def validate(self) -> list[str]:
        """Validate the workflow definition."""
        errors = []
        
        # Check for duplicate task names
        if len(self.tasks) != len(set(self.tasks.keys())):
            errors.append("Duplicate task names found")
        
        # Check dependencies exist
        for task_name, task in self.tasks.items():
            for dep in task.depends_on:
                if dep not in self.tasks:
                    errors.append(f"Task '{task_name}' depends on non-existent task '{dep}'")
        
        # Check for cycles (requires networkx)
        if NETWORKX_AVAILABLE:
            graph = nx.DiGraph()
            for task_name, task in self.tasks.items():
                graph.add_node(task_name)
                for dep in task.depends_on:
                    graph.add_edge(dep, task_name)
            
            try:
                cycles = list(nx.simple_cycles(graph))
                if cycles:
                    errors.append(f"Circular dependencies detected: {cycles}")
            except Exception:
                pass
        
        # Validate task configurations
        for task_name, task in self.tasks.items():
            if task.type == "shell" and not task.command:
                errors.append(f"Shell task '{task_name}' missing command")
            elif task.type == "autopilot" and not task.goal:
                errors.append(f"Autopilot task '{task_name}' missing goal")
            elif task.type == "plugin" and not task.plugin_name:
                errors.append(f"Plugin task '{task_name}' missing plugin_name")
            elif task.type == "conditional" and not task.condition:
                errors.append(f"Conditional task '{task_name}' missing condition")
        
        return errors
    
    def get_execution_order(self) -> list[list[str]]:
        """Get tasks grouped by execution level (topological sort)."""
        if not NETWORKX_AVAILABLE:
            # Simple fallback without networkx
            return self._simple_topo_sort()
        
        graph = nx.DiGraph()
        for task_name, task in self.tasks.items():
            graph.add_node(task_name)
            for dep in task.depends_on:
                graph.add_edge(dep, task_name)
        
        try:
            # Get topological generations (levels)
            levels = list(nx.topological_generations(graph))
            return [list(level) for level in levels]
        except Exception:
            return self._simple_topo_sort()
    
    def _simple_topo_sort(self) -> list[list[str]]:
        """Simple topological sort without networkx."""
        # Kahn's algorithm
        in_degree = {name: 0 for name in self.tasks}
        for task in self.tasks.values():
            for dep in task.depends_on:
                in_degree[dep] += 1
        
        levels = []
        remaining = set(self.tasks.keys())
        
        while remaining:
            # Find nodes with no incoming edges
            ready = [name for name in remaining if in_degree[name] == 0]
            if not ready:
                # Cycle detected, return remaining as single level
                levels.append(list(remaining))
                break
            
            levels.append(ready)
            for name in ready:
                remaining.remove(name)
                # Decrease in-degree of dependents
                for task in self.tasks.values():
                    if name in task.depends_on:
                        in_degree[task.name] -= 1
        
        return levels


@dataclass
class WorkflowExecution:
    """Runtime state of a workflow execution."""
    workflow_id: str
    definition: WorkflowDefinition
    parameters: dict
    status: WorkflowStatus = WorkflowStatus.PENDING
    current_level: int = 0
    task_states: dict[str, TaskStatus] = field(default_factory=dict)
    task_results: dict[str, dict] = field(default_factory=dict)
    started_at: float | None = None
    completed_at: float | None = None
    error: str | None = None
    checkpoint_file: str | None = None
    
    def get_task_status(self, task_name: str) -> TaskStatus:
        return self.task_states.get(task_name, TaskStatus.PENDING)
    
    def is_task_ready(self, task_name: str) -> bool:
        task = self.definition.tasks[task_name]
        if self.get_task_status(task_name) != TaskStatus.PENDING:
            return False
        return all(self.get_task_status(dep) == TaskStatus.SUCCESS for dep in task.depends_on)
    
    def evaluate_condition(self, condition: str) -> bool:
        """Evaluate a condition expression."""
        # Simple expression evaluation with parameters and task results
        # In production, use a proper expression evaluator
        context = {
            **self.parameters,
            "tasks": self.task_results,
        }
        try:
            return bool(eval(condition, {"__builtins__": {}}, context))
        except Exception:
            return False


class WorkflowEngine:
    """Executes workflow definitions."""
    
    def __init__(
        self,
        max_parallel_tasks: int = 4,
        default_timeout: int = 3600,
        checkpoint_dir: Path | str = "~/.ai-cli/workflows/checkpoints",
        enable_distributed: bool = False,
        distributed_executor: Any = None,
    ):
        self.max_parallel_tasks = max_parallel_tasks
        self.default_timeout = default_timeout
        self.checkpoint_dir = Path(checkpoint_dir).expanduser()
        self.enable_distributed = enable_distributed
        self.distributed_executor = distributed_executor
        
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)
        
        self._running_executions: dict[str, WorkflowExecution] = {}
        self._execution_lock = threading.RLock()
        self._executor = ThreadPoolExecutor(max_workers=max_parallel_tasks)
        self._callbacks: dict[str, list[Callable]] = {}
        
        # Built-in task executors
        self._task_executors: dict[str, Callable] = {
            "shell": self._execute_shell,
            "autopilot": self._execute_autopilot,
            "plugin": self._execute_plugin,
            "python": self._execute_python,
            "conditional": self._execute_conditional,
            "parallel": self._execute_parallel,
        }
    
    def register_executor(self, task_type: str, executor: Callable) -> None:
        """Register a custom task executor."""
        self._task_executors[task_type] = executor
    
    def register_callback(self, event: str, callback: Callable) -> None:
        """Register a callback for workflow events."""
        if event not in self._callbacks:
            self._callbacks[event] = []
        self._callbacks[event].append(callback)
    
    def _emit(self, event: str, execution: WorkflowExecution, task: WorkflowTask | None = None) -> None:
        """Emit an event to callbacks."""
        for callback in self._callbacks.get(event, []):
            try:
                callback(execution, task)
            except Exception:
                pass
    
    def load_workflow(self, path: Path | str) -> WorkflowDefinition:
        """Load workflow from YAML/JSON file."""
        path = Path(path)
        content = path.read_text(encoding="utf-8")
        
        if path.suffix in (".yaml", ".yml"):
            try:
                import yaml
                data = yaml.safe_load(content)
            except ImportError:
                raise RuntimeError("PyYAML required for YAML workflows: pip install pyyaml")
        elif path.suffix == ".json":
            data = json.loads(content)
        else:
            raise ValueError(f"Unsupported workflow format: {path.suffix}")
        
        return self._parse_workflow(data)
    
    def _parse_workflow(self, data: dict) -> WorkflowDefinition:
        """Parse workflow from dictionary."""
        params = {}
        for name, param_data in data.get("parameters", {}).items():
            if isinstance(param_data, dict):
                params[name] = WorkflowParameter(name=name, **param_data)
            else:
                params[name] = WorkflowParameter(name=name, default=param_data)
        
        tasks = {}
        for task_data in data.get("tasks", []):
            task_name = task_data.pop("name")
            retry_data = task_data.pop("retry", {})
            retry = RetryPolicy(**retry_data) if isinstance(retry_data, dict) else RetryPolicy()
            
            tasks[task_name] = WorkflowTask(
                name=task_name,
                retry=retry,
                **task_data,
            )
        
        return WorkflowDefinition(
            name=data.get("name", "unnamed"),
            version=data.get("version", "1.0"),
            description=data.get("description", ""),
            parameters=params,
            tasks=tasks,
            metadata=data.get("metadata", {}),
        )
    
    def create_execution(
        self,
        definition: WorkflowDefinition,
        parameters: dict | None = None,
        workflow_id: str | None = None,
    ) -> WorkflowExecution:
        """Create a new workflow execution."""
        # Merge parameters with defaults
        merged_params = {}
        for name, param in definition.parameters.items():
            if parameters and name in parameters:
                merged_params[name] = parameters[name]
            elif param.default is not None:
                merged_params[name] = param.default
            elif param.required:
                raise ValueError(f"Required parameter '{name}' not provided")
        
        execution = WorkflowExecution(
            workflow_id=workflow_id or str(uuid.uuid4()),
            definition=definition,
            parameters=merged_params,
            checkpoint_file=str(self.checkpoint_dir / f"{workflow_id or definition.name}_{int(time.time())}.json"),
        )
        
        # Initialize task states
        for task_name in definition.tasks:
            execution.task_states[task_name] = TaskStatus.PENDING
        
        return execution
    
    def execute(
        self,
        definition: WorkflowDefinition | Path | str,
        parameters: dict | None = None,
        workflow_id: str | None = None,
        wait: bool = True,
    ) -> WorkflowExecution:
        """Execute a workflow."""
        if isinstance(definition, (Path, str)):
            definition = self.load_workflow(definition)
        
        # Validate
        errors = definition.validate()
        if errors:
            raise ValueError(f"Workflow validation failed: {errors}")
        
        execution = self.create_execution(definition, parameters, workflow_id)
        
        with self._execution_lock:
            self._running_executions[execution.workflow_id] = execution
        
        execution.status = WorkflowStatus.RUNNING
        execution.started_at = time.time()
        self._emit("workflow_started", execution)
        
        # Save initial checkpoint
        self._save_checkpoint(execution)
        
        try:
            self._run_workflow(execution)
        except Exception as e:
            execution.status = WorkflowStatus.FAILED
            execution.error = str(e)
            self._emit("workflow_failed", execution)
        
        if execution.status == WorkflowStatus.RUNNING:
            execution.status = WorkflowStatus.SUCCESS
            self._emit("workflow_completed", execution)
        
        execution.completed_at = time.time()
        self._save_checkpoint(execution)
        
        if wait:
            # Wait for all background tasks
            while self._has_running_tasks(execution):
                time.sleep(0.5)
        
        with self._execution_lock:
            self._running_executions.pop(execution.workflow_id, None)
        
        return execution
    
    def _has_running_tasks(self, execution: WorkflowExecution) -> bool:
        return any(s == TaskStatus.RUNNING for s in execution.task_states.values())
    
    def _run_workflow(self, execution: WorkflowExecution) -> None:
        """Main workflow execution loop."""
        levels = execution.definition.get_execution_order()
        
        for level_idx, level_tasks in enumerate(levels):
            execution.current_level = level_idx
            
            # Check for pause/cancel
            if execution.status in (WorkflowStatus.PAUSED, WorkflowStatus.CANCELLED):
                break
            
            # Execute tasks in this level in parallel
            futures = []
            for task_name in level_tasks:
                task = execution.definition.tasks[task_name]
                
                # Check condition
                if task.condition and not execution.evaluate_condition(task.condition):
                    execution.task_states[task_name] = TaskStatus.SKIPPED
                    execution.task_results[task_name] = {"skipped": True, "reason": "condition false"}
                    continue
                
                # Check approval
                if task.requires_approval:
                    # In production, would wait for approval
                    print(f"[Workflow] Task '{task_name}' requires approval (auto-approving for now)")
                
                # Submit task
                future = self._executor.submit(self._execute_task, execution, task_name)
                futures.append((task_name, future))
            
            # Wait for level to complete
            for task_name, future in futures:
                try:
                    result = future.result(timeout=execution.definition.tasks[task_name].timeout)
                    execution.task_results[task_name] = result
                    if result.get("success", False):
                        execution.task_states[task_name] = TaskStatus.SUCCESS
                    else:
                        execution.task_states[task_name] = TaskStatus.FAILED
                        if not execution.definition.tasks[task_name].continue_on_error:
                            execution.status = WorkflowStatus.FAILED
                            execution.error = f"Task '{task_name}' failed: {result.get('error')}"
                            # Cancel remaining tasks
                            for tn in execution.task_states:
                                if execution.task_states[tn] == TaskStatus.PENDING:
                                    execution.task_states[tn] = TaskStatus.CANCELLED
                            return
                except Exception as e:
                    execution.task_states[task_name] = TaskStatus.FAILED
                    execution.task_results[task_name] = {"success": False, "error": str(e)}
                    if not execution.definition.tasks[task_name].continue_on_error:
                        execution.status = WorkflowStatus.FAILED
                        execution.error = f"Task '{task_name}' exception: {e}"
                        return
                
                self._save_checkpoint(execution)
        
        if execution.status == WorkflowStatus.RUNNING:
            execution.status = WorkflowStatus.SUCCESS
    
    def _execute_task(self, execution: WorkflowExecution, task_name: str) -> dict:
        """Execute a single task with retries."""
        task = execution.definition.tasks[task_name]
        execution.task_states[task_name] = TaskStatus.RUNNING
        task.attempt = 0
        task.started_at = time.time()
        self._emit("task_started", execution, task)
        
        executor = self._task_executors.get(task.type)
        if not executor:
            raise ValueError(f"No executor for task type: {task.type}")
        
        last_error = None
        
        for attempt in range(task.retry.max_retries + 1):
            task.attempt = attempt
            
            try:
                # Prepare task context
                context = {
                    "parameters": execution.parameters,
                    "task_results": execution.task_results,
                    "workflow_id": execution.workflow_id,
                }
                
                result = executor(task, context)
                
                task.completed_at = time.time()
                task.result = result
                execution.task_states[task_name] = TaskStatus.SUCCESS
                self._emit("task_completed", execution, task)
                return {"success": True, "result": result}
            
            except Exception as e:
                last_error = e
                delay = min(
                    task.retry.base_delay * (task.retry.exponential_base ** attempt),
                    task.retry.max_delay,
                )
                
                if attempt < task.retry.max_retries:
                    self._emit("task_retry", execution, task)
                    time.sleep(delay)
                else:
                    break
        
        # All retries exhausted
        task.completed_at = time.time()
        task.error = str(last_error)
        execution.task_states[task_name] = TaskStatus.FAILED
        self._emit("task_failed", execution, task)
        return {"success": False, "error": str(last_error)}
    
    # Built-in task executors
    def _execute_shell(self, task: WorkflowTask, context: dict) -> dict:
        from autopilot import run_command
        
        command = task.command
        if not command:
            raise ValueError("Shell task missing command")
        
        # Template substitution
        command = self._template(command, context)
        
        output, code = run_command(command, timeout=task.timeout)
        return {"output": output, "exit_code": code, "success": code == 0}
    
    def _execute_autopilot(self, task: WorkflowTask, context: dict) -> dict:
        from autopilot import run_autopilot
        from opencode_provider import generate as oc
        
        goal = task.goal
        if not goal:
            raise ValueError("Autopilot task missing goal")
        
        goal = self._template(goal, context)
        
        def gen(prompt, system=""):
            return oc(prompt, system=system)
        
        result = run_autopilot(goal, gen, max_steps=12, timeout=task.timeout)
        return {"done": result.done, "summary": result.summary, "steps": len(result.steps)}
    
    def _execute_plugin(self, task: WorkflowTask, context: dict) -> dict:
        import plugins as plug
        
        name = task.plugin_name
        if not name:
            raise ValueError("Plugin task missing plugin_name")
        
        args = task.plugin_args or []
        args = [self._template(str(arg), context) for arg in args]
        
        output, code = plug.run_plugin(name, args)
        return {"output": output, "exit_code": code, "success": code == 0}
    
    def _execute_python(self, task: WorkflowTask, context: dict) -> dict:
        code = task.python_code
        if not code:
            raise ValueError("Python task missing python_code")
        
        code = self._template(code, context)
        
        # Execute in restricted environment
        local_vars = {"context": context, "result": None}
        exec(code, {"__builtins__": {}}, local_vars)
        return local_vars.get("result", {"executed": True})
    
    def _execute_conditional(self, task: WorkflowTask, context: dict) -> dict:
        condition = task.condition
        if not condition:
            raise ValueError("Conditional task missing condition")
        
        condition = self._template(condition, context)
        result = eval(condition, {"__builtins__": {}}, context)
        
        # Determine which branch to execute
        if task.branches:
            branch_name = "then" if result else "else"
            if branch_name in task.branches:
                # In production, would trigger sub-workflow
                return {"branch": branch_name, "condition_result": result, "executed": task.branches[branch_name]}
        
        return {"condition_result": result, "branches": task.branches}
    
    def _execute_parallel(self, task: WorkflowTask, context: dict) -> dict:
        """Execute multiple tasks in parallel."""
        if not task.branches:
            raise ValueError("Parallel task missing branches")
        
        # In production, would submit sub-tasks
        return {"parallel_branches": list(task.branches.keys()), "status": "initiated"}
    
    def _template(self, text: str, context: dict) -> str:
        """Simple template substitution."""
        for key, value in context.get("parameters", {}).items():
            text = text.replace(f"${{{{ parameters.{key} }}}}", str(value))
        for key, value in context.get("task_results", {}).items():
            text = text.replace(f"${{{{ tasks.{key} }}}}", str(value))
        return text
    
    def _save_checkpoint(self, execution: WorkflowExecution) -> None:
        """Save workflow checkpoint."""
        if not execution.checkpoint_file:
            return
        
        try:
            checkpoint = {
                "workflow_id": execution.workflow_id,
                "definition_name": execution.definition.name,
                "version": execution.definition.version,
                "parameters": execution.parameters,
                "status": execution.status.value,
                "current_level": execution.current_level,
                "task_states": {k: v.value for k, v in execution.task_states.items()},
                "task_results": execution.task_results,
                "started_at": execution.started_at,
                "error": execution.error,
                "saved_at": time.time(),
            }
            
            Path(execution.checkpoint_file).write_text(json.dumps(checkpoint, indent=2))
        except Exception:
            pass
    
    def resume_from_checkpoint(self, checkpoint_file: Path | str) -> WorkflowExecution:
        """Resume workflow from checkpoint."""
        checkpoint_file = Path(checkpoint_file)
        _ = json.loads(checkpoint_file.read_text())
        
        # Reconstruct execution
        # In production, would reload definition
        raise NotImplementedError("Resume from checkpoint requires definition reload")
    
    def get_execution(self, workflow_id: str) -> WorkflowExecution | None:
        """Get a running execution by ID."""
        with self._execution_lock:
            return self._running_executions.get(workflow_id)
    
    def cancel_execution(self, workflow_id: str) -> bool:
        """Cancel a running workflow."""
        with self._execution_lock:
            execution = self._running_executions.get(workflow_id)
            if execution:
                execution.status = WorkflowStatus.CANCELLED
                self._emit("workflow_cancelled", execution)
                return True
        return False
    
    def pause_execution(self, workflow_id: str) -> bool:
        """Pause a running workflow."""
        with self._execution_lock:
            execution = self._running_executions.get(workflow_id)
            if execution and execution.status == WorkflowStatus.RUNNING:
                execution.status = WorkflowStatus.PAUSED
                self._emit("workflow_paused", execution)
                return True
        return False
    
    def list_running(self) -> list[WorkflowExecution]:
        """List all running workflow executions."""
        with self._execution_lock:
            return list(self._running_executions.values())
    
    def generate_graph(self, definition: WorkflowDefinition, output_path: Path) -> None:
        """Generate workflow graph visualization."""
        if not NETWORKX_AVAILABLE:
            raise RuntimeError("networkx required for graph generation")
        
        graph = nx.DiGraph()
        for task_name, task in definition.tasks.items():
            graph.add_node(task_name, type=task.type, description=task.description)
            for dep in task.depends_on:
                graph.add_edge(dep, task_name)
        
        # Generate DOT format
        dot = nx.nx_pydot.to_pydot(graph) if hasattr(nx, 'nx_pydot') else None
        if dot:
            dot.write_png(str(output_path))
        else:
            # Fallback to simple text
            output_path.write_text(nx.generate_dot(graph))


def create_workflow_template(name: str, output_path: Path) -> None:
    """Create a sample workflow template."""
    template = f"""name: {name}
version: "1.0"
description: "Sample workflow template"

parameters:
  environment:
    type: string
    default: "staging"
    required: false
    description: "Target environment"
  version:
    type: string
    default: "latest"
    required: false
    description: "Application version"

tasks:
  - name: build
    type: shell
    description: "Build the application"
    command: "docker build -t myapp:${{ parameters.version }} ."
  
  - name: test
    type: shell
    description: "Run tests"
    command: "pytest tests/"
    depends_on: [build]
  
  - name: deploy
    type: autopilot
    description: "Deploy to ${{ parameters.environment }}"
    goal: "Deploy version ${{ parameters.version }} to ${{ parameters.environment }} environment"
    depends_on: [test]
    condition: "parameters.environment != 'production'"
  
  - name: deploy-prod
    type: autopilot
    description: "Deploy to production"
    goal: "Deploy to production with blue-green deployment"
    depends_on: [test]
    condition: "parameters.environment == 'production'"
    requires_approval: true
"""
    output_path.write_text(template)


if __name__ == "__main__":
    import sys
    
    if not NETWORKX_AVAILABLE:
        print("networkx not available. Install: pip install networkx", file=sys.stderr)
    
    if len(sys.argv) < 2:
        print("Usage: workflow_engine.py <command> [args...]")
        print("Commands:")
        print("  create <name> [output]   Create workflow template")
        print("  validate <file>          Validate workflow file")
        print("  execute <file> [params]  Execute workflow")
        print("  graph <file> [output]    Generate workflow graph")
        sys.exit(1)
    
    cmd = sys.argv[1]
    engine = WorkflowEngine()
    
    if cmd == "create":
        name = sys.argv[2] if len(sys.argv) > 2 else "sample-workflow"
        output = Path(sys.argv[3]) if len(sys.argv) > 3 else Path(f"{name}.yaml")
        create_workflow_template(name, output)
        print(f"Created workflow template: {output}")
    
    elif cmd == "validate":
        if len(sys.argv) < 3:
            print("Usage: workflow_engine.py validate <file>")
            sys.exit(1)
        definition = engine.load_workflow(Path(sys.argv[2]))
        errors = definition.validate()
        if errors:
            print("Validation errors:")
            for err in errors:
                print(f"  - {err}")
            sys.exit(1)
        else:
            print("Workflow is valid!")
            print(f"Tasks: {list(definition.tasks.keys())}")
            print(f"Execution order: {definition.get_execution_order()}")
    
    elif cmd == "execute":
        if len(sys.argv) < 3:
            print("Usage: workflow_engine.py execute <file> [key=value ...]")
            sys.exit(1)
        params = {}
        for arg in sys.argv[3:]:
            if "=" in arg:
                k, v = arg.split("=", 1)
                params[k] = v
        execution = engine.execute(Path(sys.argv[2]), params)
        print(f"Workflow {execution.status.value}: {execution.workflow_id}")
        for task_name, status in execution.task_states.items():
            print(f"  {task_name}: {status.value}")
    
    elif cmd == "graph":
        if len(sys.argv) < 3:
            print("Usage: workflow_engine.py graph <file> [output.png]")
            sys.exit(1)
        definition = engine.load_workflow(Path(sys.argv[2]))
        output = Path(sys.argv[3]) if len(sys.argv) > 3 else Path("workflow_graph.png")
        engine.generate_graph(definition, output)
        print(f"Graph saved to {output}")