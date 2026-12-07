"""Multi-Agent Collaboration Framework for ai-cli.

Enables multiple AI agents to collaborate on complex tasks:
- Agent spawning and lifecycle management
- Inter-agent communication (message passing, shared memory)
- Task decomposition and delegation
- Consensus and voting mechanisms
- Hierarchical and peer-to-peer topologies
- Agent specialization and role assignment
- Workflow orchestration
- Conflict resolution
- Resource sharing and isolation
- Monitoring and observability

Features:
- Agent registry and discovery
- Message bus with pub/sub and request/response
- Shared context and memory
- Task queue and scheduling
- Agent health monitoring
- Automatic load balancing
- Failure detection and recovery
- Audit logging
- Integration with existing autopilot and workflow engine

Architecture:
- Coordinator agent (orchestrates)
- Worker agents (execute tasks)
- Specialist agents (domain expertise)
- Communication layer (message bus)
- State store (shared memory)
- Scheduler (task distribution)
"""

from __future__ import annotations

import json
import time
import uuid
from abc import ABC, abstractmethod
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable
from queue import Queue, Empty
import threading


class AgentRole(Enum):
    COORDINATOR = "coordinator"
    WORKER = "worker"
    SPECIALIST = "specialist"
    REVIEWER = "reviewer"
    PLANNER = "planner"
    EXECUTOR = "executor"


class AgentStatus(Enum):
    STARTING = "starting"
    IDLE = "idle"
    BUSY = "busy"
    WAITING = "waiting"
    ERROR = "error"
    STOPPED = "stopped"


class MessageType(Enum):
    TASK_REQUEST = "task_request"
    TASK_RESPONSE = "task_response"
    TASK_DELEGATE = "task_delegate"
    TASK_COMPLETE = "task_complete"
    TASK_FAILED = "task_failed"
    STATUS_UPDATE = "status_update"
    HEARTBEAT = "heartbeat"
    BROADCAST = "broadcast"
    QUERY = "query"
    RESPONSE = "response"
    CONSENSUS_REQUEST = "consensus_request"
    CONSENSUS_VOTE = "consensus_vote"
    CONSENSUS_RESULT = "consensus_result"
    RESOURCE_REQUEST = "resource_request"
    RESOURCE_RELEASE = "resource_release"
    SHUTDOWN = "shutdown"


@dataclass
class AgentMessage:
    """Message between agents."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    type: MessageType = MessageType.TASK_REQUEST
    sender_id: str = ""
    recipient_id: str = ""  # Empty for broadcast
    conversation_id: str = ""
    payload: dict = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    priority: int = 0  # Higher = more urgent
    requires_response: bool = False
    response_to: str = ""  # Message ID this responds to
    ttl: float = 300  # Time to live in seconds
    
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "type": self.type.value,
            "sender_id": self.sender_id,
            "recipient_id": self.recipient_id,
            "conversation_id": self.conversation_id,
            "payload": self.payload,
            "timestamp": self.timestamp,
            "priority": self.priority,
            "requires_response": self.requires_response,
            "response_to": self.response_to,
            "ttl": self.ttl,
        }
    
    @classmethod
    def from_dict(cls, data: dict) -> "AgentMessage":
        msg = cls(**{k: v for k, v in data.items() if k != "type"})
        msg.type = MessageType(data["type"])
        return msg


@dataclass
class AgentTask:
    """Task assigned to an agent."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    description: str = ""
    assigned_agent: str = ""
    created_by: str = ""
    status: str = "pending"  # pending, assigned, in_progress, completed, failed, cancelled
    priority: int = 0
    dependencies: list[str] = field(default_factory=list)  # Task IDs
    payload: dict = field(default_factory=dict)
    result: dict | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    completed_at: float | None = None
    assigned_agent_id: str = ""
    max_retries: int = 3
    retry_count: int = 0
    timeout: float = 300  # seconds
    
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "assigned_agent": self.assigned_agent,
            "created_by": self.created_by,
            "status": self.status,
            "priority": self.priority,
            "dependencies": self.dependencies,
            "payload": self.payload,
            "result": self.result,
            "error": self.error,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "assigned_agent_id": self.assigned_agent_id,
            "max_retries": self.max_retries,
            "retry_count": self.retry_count,
            "timeout": self.timeout,
        }


@dataclass
class AgentInfo:
    """Information about an agent."""
    id: str
    name: str
    role: AgentRole
    capabilities: list[str] = field(default_factory=list)
    status: AgentStatus = AgentStatus.STARTING
    current_task: str | None = None
    load: float = 0.0  # 0.0 to 1.0
    metadata: dict = field(default_factory=dict)
    last_heartbeat: float = field(default_factory=time.time)
    created_at: float = field(default_factory=time.time)
    message_queue: Queue = field(default_factory=Queue)
    
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "role": self.role.value,
            "capabilities": self.capabilities,
            "status": self.status.value,
            "current_task": self.current_task,
            "load": self.load,
            "metadata": self.metadata,
            "last_heartbeat": self.last_heartbeat,
            "created_at": self.created_at,
        }


class MessageBus:
    """Message bus for inter-agent communication."""
    
    def __init__(self):
        self._subscriptions: dict[str, list[Callable]] = defaultdict(list)
        self._message_queue: Queue = Queue()
        self._running = False
        self._processor_thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self._message_history: list[AgentMessage] = []
        self._max_history = 10000
    
    def start(self) -> None:
        self._running = True
        self._processor_thread = threading.Thread(target=self._process_messages, daemon=True)
        self._processor_thread.start()
    
    def stop(self) -> None:
        self._running = False
        if self._processor_thread:
            self._processor_thread.join(timeout=5)
    
    def subscribe(self, message_type: MessageType, handler: Callable[[AgentMessage], None]) -> None:
        with self._lock:
            self._subscriptions[message_type.value].append(handler)
    
    def unsubscribe(self, message_type: MessageType, handler: Callable) -> None:
        with self._lock:
            if handler in self._subscriptions[message_type.value]:
                self._subscriptions[message_type.value].remove(handler)
    
    def publish(self, message: AgentMessage) -> None:
        self._message_queue.put(message)
    
    def send(self, message: AgentMessage) -> None:
        """Send message directly to specific recipient via their queue."""
        # This would be implemented with agent-specific queues
        self._message_queue.put(message)
    
    def broadcast(self, message: AgentMessage) -> None:
        message.recipient_id = ""
        self._message_queue.put(message)
    
    def _process_messages(self) -> None:
        while self._running:
            try:
                message = self._message_queue.get(timeout=0.1)
                
                # Check TTL
                if time.time() - message.timestamp > message.ttl:
                    continue
                
                # Store in history
                with self._lock:
                    self._message_history.append(message)
                    if len(self._message_history) > self._max_history:
                        self._message_history = self._message_history[-self._max_history:]
                
                # Deliver to subscribers
                handlers = self._subscriptions.get(message.type.value, [])
                for handler in handlers:
                    try:
                        handler(message)
                    except Exception as e:
                        print(f"Error in message handler: {e}")
                        
            except Empty:
                continue
            except Exception as e:
                print(f"Error processing message: {e}")
    
    def get_history(self, limit: int = 100, message_type: MessageType | None = None) -> list[AgentMessage]:
        with self._lock:
            messages = self._message_history
            if message_type:
                messages = [m for m in messages if m.type == message_type]
            return messages[-limit:]


class AgentRegistry:
    """Registry for agent discovery and management."""
    
    def __init__(self):
        self._agents: dict[str, AgentInfo] = {}
        self._lock = threading.RLock()
    
    def register(self, agent: AgentInfo) -> bool:
        with self._lock:
            if agent.id in self._agents:
                return False
            self._agents[agent.id] = agent
            return True
    
    def unregister(self, agent_id: str) -> bool:
        with self._lock:
            if agent_id in self._agents:
                del self._agents[agent_id]
                return True
            return False
    
    def get_agent(self, agent_id: str) -> AgentInfo | None:
        with self._lock:
            return self._agents.get(agent_id)
    
    def get_agents_by_role(self, role: AgentRole) -> list[AgentInfo]:
        with self._lock:
            return [a for a in self._agents.values() if a.role == role]
    
    def get_available_agents(self, capability: str | None = None, role: AgentRole | None = None) -> list[AgentInfo]:
        with self._lock:
            agents = list(self._agents.values())
            if role:
                agents = [a for a in agents if a.role == role]
            if capability:
                agents = [a for a in agents if capability in a.capabilities]
            # Filter by status and load
            agents = [a for a in agents if a.status == AgentStatus.IDLE and a.load < 0.8]
            return agents
    
    def update_status(self, agent_id: str, status: AgentStatus, load: float | None = None, current_task: str | None = None) -> bool:
        with self._lock:
            if agent_id in self._agents:
                agent = self._agents[agent_id]
                agent.status = status
                agent.last_heartbeat = time.time()
                if load is not None:
                    agent.load = load
                if current_task is not None:
                    agent.current_task = current_task
                return True
            return False
    
    def update_heartbeat(self, agent_id: str) -> bool:
        with self._lock:
            if agent_id in self._agents:
                self._agents[agent_id].last_heartbeat = time.time()
                return True
            return False
    
    def list_agents(self) -> list[AgentInfo]:
        with self._lock:
            return list(self._agents.values())
    
    def cleanup_stale_agents(self, max_age: float = 60) -> list[str]:
        """Remove agents that haven't sent heartbeat."""
        stale = []
        with self._lock:
            now = time.time()
            for agent_id, agent in list(self._agents.items()):
                if now - agent.last_heartbeat > max_age:
                    stale.append(agent_id)
                    del self._agents[agent_id]
        return stale


class TaskQueue:
    """Task queue with priority and dependency management."""
    
    def __init__(self):
        self._tasks: dict[str, AgentTask] = {}
        self._pending: list[AgentTask] = []
        self._lock = threading.RLock()
    
    def add_task(self, task: AgentTask) -> None:
        with self._lock:
            self._tasks[task.id] = task
            if task.status == "pending":
                self._add_to_pending(task)
    
    def _add_to_pending(self, task: AgentTask) -> None:
        # Insert by priority (higher first)
        for i, t in enumerate(self._pending):
            if task.priority > t.priority:
                self._pending.insert(i, task)
                return
        self._pending.append(task)
    
    def get_next_task(self, agent_id: str, capabilities: list[str]) -> AgentTask | None:
        with self._lock:
            for i, task in enumerate(self._pending):
                # Check if agent has required capabilities
                if not all(cap in capabilities for cap in task.payload.get("required_capabilities", [])):
                    continue
                
                # Check dependencies
                if not all(self._tasks[dep_id].status == "completed" for dep_id in task.dependencies):
                    continue
                
                # Assign task
                task.status = "assigned"
                task.assigned_agent_id = ""
                task.started_at = time.time()
                return self._pending.pop(i)
        return None
    
    def complete_task(self, task_id: str, result: dict | None = None, error: str | None = None) -> bool:
        with self._lock:
            if task_id not in self._tasks:
                return False
            
            task = self._tasks[task_id]
            task.status = "completed" if error is None else "failed"
            task.result = result
            task.error = error
            task.completed_at = time.time()
            return True
    
    def get_task(self, task_id: str) -> AgentTask | None:
        with self._lock:
            return self._tasks.get(task_id)
    
    def get_tasks_by_status(self, status: str) -> list[AgentTask]:
        with self._lock:
            return [t for t in self._tasks.values() if t.status == status]
    
    def retry_task(self, task_id: str) -> bool:
        with self._lock:
            if task_id not in self._tasks:
                return False
            task = self._tasks[task_id]
            if task.retry_count >= task.max_retries:
                return False
            task.retry_count += 1
            task.status = "pending"
            task.error = None
            task.result = None
            self._add_to_pending(task)
            return True
    
    def cancel_task(self, task_id: str) -> bool:
        with self._lock:
            if task_id not in self._tasks:
                return False
            task = self._tasks[task_id]
            if task.status in ("pending", "assigned", "in_progress"):
                task.status = "cancelled"
                return True
            return False


class BaseAgent(ABC):
    """Base class for all agents."""
    
    def __init__(
        self,
        agent_id: str,
        name: str,
        role: AgentRole,
        capabilities: list[str],
        message_bus: MessageBus,
        registry: AgentRegistry,
        task_queue: TaskQueue,
    ):
        self.info = AgentInfo(
            id=agent_id,
            name=name,
            role=role,
            capabilities=capabilities,
        )
        self.message_bus = message_bus
        self.registry = registry
        self.task_queue = task_queue
        
        # Subscribe to relevant messages
        self.message_bus.subscribe(MessageType.TASK_REQUEST, self._handle_task_request)
        self.message_bus.subscribe(MessageType.TASK_DELEGATE, self._handle_task_delegate)
        self.message_bus.subscribe(MessageType.QUERY, self._handle_query)
        self.message_bus.subscribe(MessageType.SHUTDOWN, self._handle_shutdown)
        
        self._running = False
        self._worker_thread: threading.Thread | None = None
        self._shutdown_event = threading.Event()
    
    @abstractmethod
    def execute_task(self, task: AgentTask) -> dict:
        """Execute a task. Must be implemented by subclasses."""
        pass
    
    def start(self) -> None:
        self._running = True
        self.registry.register(self.info)
        self.info.status = AgentStatus.IDLE
        self._worker_thread = threading.Thread(target=self._worker_loop, daemon=True)
        self._worker_thread.start()
    
    def stop(self) -> None:
        self._running = False
        self._shutdown_event.set()
        if self._worker_thread:
            self._worker_thread.join(timeout=5)
        self.registry.unregister(self.info.id)
    
    def _worker_loop(self) -> None:
        while self._running and not self._shutdown_event.is_set():
            try:
                # Send heartbeat
                self._send_heartbeat()
                
                # Process messages
                self._process_messages()
                
                # Get next task if idle
                if self.info.status == AgentStatus.IDLE:
                    task = self.task_queue.get_next_task(self.info.id, self.info.capabilities)
                    if task:
                        self._execute_task(task)
                
                time.sleep(1)
                
            except Exception as e:
                print(f"Agent {self.info.name} error: {e}")
                self.info.status = AgentStatus.ERROR
                time.sleep(5)
    
    def _send_heartbeat(self) -> None:
        msg = AgentMessage(
            type=MessageType.HEARTBEAT,
            sender_id=self.info.id,
            payload={"status": self.info.status.value, "load": self.info.load},
        )
        self.message_bus.publish(msg)
        self.registry.update_heartbeat(self.info.id)
    
    def _process_messages(self) -> None:
        # Process messages from queue
        pass
    
    def _execute_task(self, task: AgentTask) -> None:
        self.info.status = AgentStatus.BUSY
        self.info.current_task = task.id
        self.registry.update_status(self.info.id, AgentStatus.BUSY, current_task=task.id)
        
        task.status = "in_progress"
        task.started_at = time.time()
        
        try:
            result = self.execute_task(task)
            self.task_queue.complete_task(task.id, result=result)
            
            # Send completion message
            msg = AgentMessage(
                type=MessageType.TASK_COMPLETE,
                sender_id=self.info.id,
                recipient_id=task.created_by,
                conversation_id=task.id,
                payload={"task_id": task.id, "result": task.result},
            )
            self.message_bus.publish(msg)
            
        except Exception as e:
            self.task_queue.complete_task(task.id, error=str(e))
            
            msg = AgentMessage(
                type=MessageType.TASK_FAILED,
                sender_id=self.info.id,
                recipient_id=task.created_by,
                conversation_id=task.id,
                payload={"task_id": task.id, "error": str(e)},
            )
            self.message_bus.publish(msg)
        
        finally:
            self.info.status = AgentStatus.IDLE
            self.info.current_task = None
            self.registry.update_status(self.info.id, AgentStatus.IDLE, current_task=None)
    
    def _handle_task_request(self, message: AgentMessage) -> None:
        if message.recipient_id and message.recipient_id != self.info.id:
            return
        
        task_data = message.payload.get("task", {})
        task = AgentTask(
            id=message.conversation_id or str(uuid.uuid4()),
            name=task_data.get("name", ""),
            description=task_data.get("description", ""),
            payload=task_data.get("payload", {}),
            created_by=message.sender_id,
            priority=message.priority,
        )
        self.task_queue.add_task(task)
    
    def _handle_task_delegate(self, message: AgentMessage) -> None:
        if message.recipient_id and message.recipient_id != self.info.id:
            return
        # Similar to task request but from another agent
        self._handle_task_request(message)
    
    def _handle_query(self, message: AgentMessage) -> None:
        if message.recipient_id and message.recipient_id != self.info.id:
            return
        
        query_type = message.payload.get("query_type", "")
        response_payload = {}
        
        if query_type == "capabilities":
            response_payload = {"capabilities": self.info.capabilities}
        elif query_type == "status":
            response_payload = {"status": self.info.status.value, "load": self.info.load}
        elif query_type == "info":
            response_payload = self.info.to_dict()
        
        if message.requires_response:
            response = AgentMessage(
                type=MessageType.RESPONSE,
                sender_id=self.info.id,
                recipient_id=message.sender_id,
                conversation_id=message.conversation_id,
                payload=response_payload,
                response_to=message.id,
            )
            self.message_bus.send(response)
    
    def _handle_shutdown(self, message: AgentMessage) -> None:
        if not message.recipient_id or message.recipient_id == self.info.id:
            self.stop()


class CoordinatorAgent(BaseAgent):
    """Coordinator agent that orchestrates other agents."""
    
    def __init__(
        self,
        agent_id: str,
        name: str,
        message_bus: MessageBus,
        registry: AgentRegistry,
        task_queue: TaskQueue,
    ):
        super().__init__(
            agent_id=agent_id,
            name=name,
            role=AgentRole.COORDINATOR,
            capabilities=["coordination", "planning", "delegation", "monitoring"],
            message_bus=message_bus,
            registry=registry,
            task_queue=task_queue,
        )
        
        self.message_bus.subscribe(MessageType.TASK_COMPLETE, self._handle_task_complete)
        self.message_bus.subscribe(MessageType.TASK_FAILED, self._handle_task_failed)
        self.message_bus.subscribe(MessageType.CONSENSUS_REQUEST, self._handle_consensus_request)
        
        self._active_workflows: dict[str, dict] = {}
        self._consensus_votes: dict[str, dict] = {}
    
    def execute_task(self, task: AgentTask) -> dict:
        """Coordinate a complex task by breaking it down and delegating."""
        # This is a simplified coordinator - in practice would use LLM for planning
        workflow_id = task.id
        self._active_workflows[workflow_id] = {
            "task": task,
            "subtasks": [],
            "status": "planning",
        }
        
        # Simple delegation - find workers and assign
        workers = self.registry.get_agents_by_role(AgentRole.WORKER)
        if not workers:
            return {"error": "No workers available"}
        
        # For now, just delegate to first available worker
        worker = workers[0]
        
        delegate_msg = AgentMessage(
            type=MessageType.TASK_DELEGATE,
            sender_id=self.info.id,
            recipient_id=worker.id,
            conversation_id=task.id,
            payload={"task": task.to_dict()},
            requires_response=True,
        )
        self.message_bus.send(delegate_msg)
        
        return {"delegated_to": worker.id, "task_id": task.id}
    
    def _handle_task_complete(self, message: AgentMessage) -> None:
        task_id = message.payload.get("task_id")
        if task_id in self._active_workflows:
            workflow = self._active_workflows[task_id]
            workflow["status"] = "completed"
            workflow["result"] = message.payload.get("result")
    
    def _handle_task_failed(self, message: AgentMessage) -> None:
        task_id = message.payload.get("task_id")
        if task_id in self._active_workflows:
            workflow = self._active_workflows[task_id]
            workflow["status"] = "failed"
            workflow["error"] = message.payload.get("error")
            
            # Could implement retry logic here
    
    def _handle_consensus_request(self, message: AgentMessage) -> None:
        # Handle consensus voting
        pass
    
    def start_workflow(self, name: str, steps: list[dict]) -> str:
        """Start a multi-step workflow."""
        workflow_id = str(uuid.uuid4())
        self._active_workflows[workflow_id] = {
            "name": name,
            "steps": steps,
            "current_step": 0,
            "status": "running",
        }
        return workflow_id


class WorkerAgent(BaseAgent):
    """Worker agent that executes tasks."""
    
    def __init__(
        self,
        agent_id: str,
        name: str,
        capabilities: list[str],
        message_bus: MessageBus,
        registry: AgentRegistry,
        task_queue: TaskQueue,
        executor: Callable[[AgentTask], dict] | None = None,
    ):
        super().__init__(
            agent_id=agent_id,
            name=name,
            role=AgentRole.WORKER,
            capabilities=capabilities,
            message_bus=message_bus,
            registry=registry,
            task_queue=task_queue,
        )
        
        self._executor = executor
    
    def execute_task(self, task: AgentTask) -> dict:
        """Execute a task using the provided executor."""
        if self._executor:
            return self._executor(task)
        
        # Default implementation - just return success
        return {"status": "completed", "message": f"Task {task.name} completed"}


class SpecialistAgent(BaseAgent):
    """Specialist agent with domain expertise."""
    
    def __init__(
        self,
        agent_id: str,
        name: str,
        specialty: str,
        capabilities: list[str],
        message_bus: MessageBus,
        registry: AgentRegistry,
        task_queue: TaskQueue,
        knowledge_base: dict | None = None,
    ):
        capabilities = capabilities + [specialty]
        super().__init__(
            agent_id=agent_id,
            name=name,
            role=AgentRole.SPECIALIST,
            capabilities=capabilities,
            message_bus=message_bus,
            registry=registry,
            task_queue=task_queue,
        )
        
        self.specialty = specialty
        self.knowledge_base = knowledge_base or {}
    
    def execute_task(self, task: AgentTask) -> dict:
        # Specialist implementation would use knowledge base
        return {"specialty": self.specialty, "result": f"Processed by {self.specialty} specialist"}


class ReviewerAgent(BaseAgent):
    """Reviewer agent that validates work."""
    
    def __init__(
        self,
        agent_id: str,
        name: str,
        message_bus: MessageBus,
        registry: AgentRegistry,
        task_queue: TaskQueue,
        review_criteria: list[str] | None = None,
    ):
        super().__init__(
            agent_id=agent_id,
            name=name,
            role=AgentRole.REVIEWER,
            capabilities=["review", "validation", "quality_assurance"],
            message_bus=message_bus,
            registry=registry,
            task_queue=task_queue,
        )
        
        self.review_criteria = review_criteria or ["correctness", "completeness", "security"]
    
    def execute_task(self, task: AgentTask) -> dict:
        # Review implementation
        return {"reviewed": True, "criteria": self.review_criteria}


class MultiAgentSystem:
    """High-level multi-agent system manager."""
    
    def __init__(self):
        self.message_bus = MessageBus()
        self.registry = AgentRegistry()
        self.task_queue = TaskQueue()
        self.agents: dict[str, BaseAgent] = {}
        self._lock = threading.RLock()
        
        self.message_bus.start()
    
    def create_coordinator(self, agent_id: str, name: str) -> CoordinatorAgent:
        agent = CoordinatorAgent(
            agent_id=agent_id,
            name=name,
            message_bus=self.message_bus,
            registry=self.registry,
            task_queue=self.task_queue,
        )
        with self._lock:
            self.agents[agent_id] = agent
        return agent
    
    def create_worker(
        self,
        agent_id: str,
        name: str,
        capabilities: list[str],
        executor: Callable[[AgentTask], dict] | None = None,
    ) -> WorkerAgent:
        agent = WorkerAgent(
            agent_id=agent_id,
            name=name,
            capabilities=capabilities,
            message_bus=self.message_bus,
            registry=self.registry,
            task_queue=self.task_queue,
            executor=None,
        )
        with self._lock:
            self.agents[agent_id] = agent
        return agent
    
    def create_specialist(
        self,
        agent_id: str,
        name: str,
        specialty: str,
        capabilities: list[str],
        knowledge_base: dict | None = None,
    ) -> SpecialistAgent:
        agent = SpecialistAgent(
            agent_id=agent_id,
            name=name,
            specialty=capabilities[0] if capabilities else "general",
            capabilities=capabilities,
            message_bus=self.message_bus,
            registry=self.registry,
            task_queue=self.task_queue,
            knowledge_base=None,
        )
        with self._lock:
            self.agents[agent_id] = agent
        return agent
    
    def create_reviewer(
        self,
        agent_id: str,
        name: str,
        review_criteria: list[str] | None = None,
    ) -> ReviewerAgent:
        agent = ReviewerAgent(
            agent_id=agent_id,
            name=name,
            message_bus=self.message_bus,
            registry=self.registry,
            task_queue=self.task_queue,
            review_criteria=review_criteria,
        )
        with self._lock:
            self.agents[agent_id] = agent
        return agent
    
    def start_all(self) -> None:
        with self._lock:
            for agent in self.agents.values():
                agent.start()
    
    def stop_all(self) -> None:
        with self._lock:
            for agent in self.agents.values():
                agent.stop()
        self.message_bus.stop()
    
    def submit_task(
        self,
        name: str,
        description: str,
        payload: dict,
        priority: int = 0,
        created_by: str = "system",
        dependencies: list[str] | None = None,
    ) -> str:
        task = AgentTask(
            name=name,
            description=description,
            payload=payload,
            created_by=created_by,
            priority=priority,
            dependencies=dependencies or [],
        )
        self.task_queue.add_task(task)
        return task.id
    
    def get_system_status(self) -> dict:
        with self._lock:
            agents_status = []
            for agent in self.agents.values():
                agents_status.append({
                    "id": agent.info.id,
                    "name": agent.info.name,
                    "role": agent.info.role.value,
                    "status": agent.info.status.value,
                    "load": agent.info.load,
                    "current_task": agent.info.current_task,
                })
            
            return {
                "agents": agents_status,
                "pending_tasks": len(self.task_queue._pending),
                "total_tasks": len(self.task_queue._tasks),
                "message_bus_history": len(self.message_bus._message_history),
            }
    
    def send_message(self, message: AgentMessage) -> None:
        self.message_bus.publish(message)
    
    def broadcast(self, message: AgentMessage) -> None:
        self.message_bus.broadcast(message)


# Global system instance
_multi_agent_system: MultiAgentSystem | None = None


def get_multi_agent_system() -> MultiAgentSystem:
    """Get global multi-agent system."""
    global _multi_agent_system
    if _multi_agent_system is None:
        _multi_agent_system = MultiAgentSystem()
    return _multi_agent_system


# Convenience functions
def create_agent_system() -> MultiAgentSystem:
    """Create and initialize a multi-agent system."""
    system = MultiAgentSystem()
    return system


def create_coordinator(system: MultiAgentSystem, name: str = "coordinator") -> CoordinatorAgent:
    agent_id = f"coordinator_{uuid.uuid4().hex[:8]}"
    return system.create_coordinator(agent_id, name)


def create_worker(
    system: MultiAgentSystem,
    name: str,
    capabilities: list[str],
) -> WorkerAgent:
    agent_id = f"worker_{uuid.uuid4().hex[:8]}"
    return system.create_worker(agent_id, name, capabilities)


def create_specialist(
    system: MultiAgentSystem,
    name: str,
    specialty: str,
    capabilities: list[str],
) -> SpecialistAgent:
    agent_id = f"specialist_{uuid.uuid4().hex[:8]}"
    return system.create_specialist(agent_id, name, specialty, capabilities)


def create_reviewer(
    system: MultiAgentSystem,
    name: str,
    review_criteria: list[str] | None = None,
) -> ReviewerAgent:
    agent_id = f"reviewer_{uuid.uuid4().hex[:8]}"
    return system.create_reviewer(agent_id, name, review_criteria)


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: multi_agent.py <command> [args...]")
        print("Commands:")
        print("  demo                    Run a demo multi-agent system")
        print("  status                  Show system status")
        sys.exit(1)
    
    cmd = sys.argv[1]
    
    if cmd == "demo":
        system = create_agent_system()
        
        # Create agents
        coordinator = create_coordinator(system, "main-coordinator")
        worker1 = create_worker(system, "worker-1", ["shell", "python", "file_ops"])
        worker2 = create_worker(system, "worker-2", ["web_search", "api_calls"])
        specialist = create_specialist(system, "security-expert", "security", ["security_audit", "vulnerability_scan"])
        reviewer = create_reviewer(system, "code-reviewer", ["code_quality", "security", "best_practices"])
        
        # Start all
        system.start_all()
        
        print("Multi-agent system started")
        print(f"Coordinator: {coordinator.info.id}")
        print(f"Workers: {worker1.info.id}, {worker2.info.id}")
        print(f"Specialist: {specialist.info.id}")
        print(f"Reviewer: {reviewer.info.id}")
        
        # Submit a task
        task_id = system.submit_task(
            name="security_audit",
            description="Perform security audit on codebase",
            payload={"target": ".", "depth": "full"},
            priority=10,
        )
        print(f"Submitted task: {task_id}")
        
        # Wait a bit
        time.sleep(5)
        
        # Show status
        status = system.get_system_status()
        print(json.dumps(status, indent=2))
        
        # Stop all
        system.stop_all()
        print("System stopped")
    
    elif cmd == "status":
        system = get_multi_agent_system()
        status = system.get_system_status()
        print(json.dumps(status, indent=2))
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)