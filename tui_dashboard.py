"""TUI Dashboard for ai-cli agents.

Provides a real-time terminal UI for monitoring agent execution:
- Live step output
- Resource usage (CPU, memory)
- Command history
- Safety gate status
- Sandbox status
- Checkpoint/resume info

Built with textual (rich-based TUI framework).
"""

from __future__ import annotations

import sys
import time
import threading
from dataclasses import dataclass, field
from queue import Queue, Empty

# Check if textual is available
TEXTUAL_AVAILABLE = False
try:
    from textual.app import App, ComposeResult
    from textual.containers import Container, Horizontal, Vertical
    from textual.widgets import Header, Footer, Static, DataTable, Log, Sparkline
    from textual.reactive import reactive
    TEXTUAL_AVAILABLE = True
except ImportError:
    pass


@dataclass
class StepInfo:
    """Information about an execution step."""
    number: int
    command: str
    output: str = ""
    status: str = "pending"  # pending, running, ok, failed, blocked
    timestamp: float = field(default_factory=time.time)
    duration: float = 0.0
    exit_code: int | None = None
    danger_level: str = ""


@dataclass
class AgentState:
    """Current state of the agent."""
    goal: str = ""
    status: str = "idle"  # idle, planning, running, paused, complete, error
    current_step: int = 0
    total_steps: int = 0
    steps: list[StepInfo] = field(default_factory=list)
    sandbox_backend: str | None = None
    sandbox_active: bool = False
    model: str = ""
    provider: str = ""
    start_time: float = field(default_factory=time.time)
    checkpoint_file: str | None = None
    last_error: str = ""


class AgentDashboard(App):
    """TUI Dashboard for monitoring agent execution."""
    
    CSS = """
    Screen {
        layout: vertical;
    }
    
    #header {
        height: 3;
        border: solid $primary;
        padding: 0 1;
    }
    
    #main {
        layout: horizontal;
        height: 1fr;
    }
    
    #left-panel {
        width: 60%;
        border: solid $secondary;
        padding: 1;
    }
    
    #right-panel {
        width: 40%;
        border: solid $secondary;
        padding: 1;
    }
    
    #steps-table {
        height: 1fr;
    }
    
    #resources {
        height: 12;
        border: solid $accent;
        padding: 1;
    }
    
    #sandbox-info {
        height: 8;
        border: solid $accent;
        padding: 1;
    }
    
    #logs {
        height: 1fr;
        border: solid $primary;
        padding: 1;
    }
    
    .status-idle { color: $text-muted; }
    .status-running { color: $success; }
    .status-planning { color: $warning; }
    .status-paused { color: $warning; }
    .status-complete { color: $success; }
    .status-error { color: $error; }
    
    .step-pending { color: $text-muted; }
    .step-running { color: $warning; }
    .step-ok { color: $success; }
    .step-failed { color: $error; }
    .step-blocked { color: $error; }
    """
    
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("p", "pause", "Pause/Resume"),
        ("r", "refresh", "Refresh"),
        ("s", "screenshot", "Screenshot"),
    ]
    
    agent_state = reactive(AgentState())
    update_queue: Queue = Queue()
    _monitor_thread: threading.Thread | None = None
    
    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        
        with Container(id="main"):
            with Vertical(id="left-panel"):
                yield Static("📋 Execution Steps", id="steps-title")
                yield DataTable(id="steps-table", cursor_type="row")
                
                with Horizontal():
                    with Vertical(id="resources"):
                        yield Static("📊 Resources", id="resources-title")
                        yield Static("", id="cpu-usage")
                        yield Static("", id="memory-usage")
                        yield Sparkline(id="cpu-sparkline", summary_function=max)
                        yield Sparkline(id="memory-sparkline", summary_function=max)
                    
                    with Vertical(id="sandbox-info"):
                        yield Static("🔒 Sandbox", id="sandbox-title")
                        yield Static("", id="sandbox-status")
                        yield Static("", id="sandbox-details")
            
            with Vertical(id="right-panel"):
                yield Static("📝 Live Output", id="logs-title")
                yield Log(id="logs", highlight=True, markup=True)
        
        yield Footer()
    
    def on_mount(self) -> None:
        """Initialize the dashboard."""
        # Setup steps table
        table = self.query_one("#steps-table", DataTable)
        table.add_columns("#", "Status", "Command", "Duration", "Exit", "Danger")
        table.zebra_stripes = True
        
        # Start monitoring thread
        self._monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._monitor_thread.start()
        
        # Schedule periodic updates
        self.set_interval(0.5, self._process_updates)
        self.set_interval(1.0, self._update_resources)
        self.set_interval(2.0, self._refresh_display)
    
    def _monitor_loop(self) -> None:
        """Background thread for monitoring agent."""
        # This would connect to the actual agent process
        # For now, it's a placeholder that accepts updates via queue
        pass
    
    def _process_updates(self) -> None:
        """Process queued updates from the agent."""
        try:
            while True:
                update = self.update_queue.get_nowait()
                self._apply_update(update)
        except Empty:
            pass
    
    def _apply_update(self, update: dict) -> None:
        """Apply an update to the agent state."""
        update_type = update.get("type")
        
        if update_type == "state":
            self.agent_state = update["state"]
        elif update_type == "step":
            step_info = update["step"]
            # Update or add step
            existing = None
            for i, s in enumerate(self.agent_state.steps):
                if s.number == step_info.number:
                    existing = i
                    break
            
            if existing is not None:
                self.agent_state.steps[existing] = step_info
            else:
                self.agent_state.steps.append(step_info)
        elif update_type == "log":
            log = self.query_one("#logs", Log)
            log.write_line(update["message"])
        elif update_type == "resource":
            # Update resource display
            pass
    
    def _update_resources(self) -> None:
        """Update resource usage display."""
        try:
            import psutil
            process = psutil.Process()
            cpu = process.cpu_percent(interval=0.1)
            mem = process.memory_info().rss / 1024 / 1024  # MB
            
            self.query_one("#cpu-usage", Static).update(f"CPU: {cpu:.1f}%")
            self.query_one("#memory-usage", Static).update(f"Memory: {mem:.1f} MB")
            
            # Update sparklines
            cpu_spark = self.query_one("#cpu-sparkline", Sparkline)
            mem_spark = self.query_one("#memory-sparkline", Sparkline)
            
            # Keep last 60 data points
            if not hasattr(self, '_cpu_data'):
                self._cpu_data = []
                self._mem_data = []
            
            self._cpu_data.append(cpu)
            self._mem_data.append(mem)
            
            if len(self._cpu_data) > 60:
                self._cpu_data.pop(0)
                self._mem_data.pop(0)
            
            cpu_spark.data = self._cpu_data
            mem_spark.data = self._mem_data
            
        except ImportError:
            self.query_one("#cpu-usage", Static).update("CPU: N/A (psutil not installed)")
            self.query_one("#memory-usage", Static).update("Memory: N/A")
        except Exception:
            pass
    
    def _refresh_display(self) -> None:
        """Refresh the display with current agent state."""
        # Update steps table
        table = self.query_one("#steps-table", DataTable)
        table.clear()
        
        for step in self.agent_state.steps:
            status_class = f"step-{step.status}"
            status_display = f"[{status_class}]{step.status.upper()}[/]"
            
            duration = f"{step.duration:.1f}s" if step.duration > 0 else "-"
            exit_code = str(step.exit_code) if step.exit_code is not None else "-"
            danger = step.danger_level or "-"
            
            table.add_row(
                str(step.number),
                status_display,
                step.command[:60] + ("..." if len(step.command) > 60 else ""),
                duration,
                exit_code,
                danger,
            )
        
        # Update sandbox info
        sandbox_status = self.query_one("#sandbox-status", Static)
        sandbox_details = self.query_one("#sandbox-details", Static)
        
        if self.agent_state.sandbox_active:
            sandbox_status.update(f"[green]Active[/] ({self.agent_state.sandbox_backend})")
            sandbox_details.update(
                f"Backend: {self.agent_state.sandbox_backend}\n"
                f"Status: Running\n"
                f"Isolation: Namespaces + Seccomp"
            )
        else:
            sandbox_status.update("[yellow]Inactive[/]")
            sandbox_details.update("No sandbox configured")
        
        # Update status in header
        status = self.agent_state.status
        status_class = f"status-{status}"
        self.title = f"[bold]{status_class}]ai-cli Agent: {self.agent_state.goal[:50]}[/]"
    
    def action_pause(self) -> None:
        """Toggle pause/resume."""
        if self.agent_state.status == "running":
            self.agent_state.status = "paused"
            self.update_queue.put({"type": "control", "action": "pause"})
        elif self.agent_state.status == "paused":
            self.agent_state.status = "running"
            self.update_queue.put({"type": "control", "action": "resume"})
    
    def action_screenshot(self) -> None:
        """Save screenshot."""
        self.save_screenshot(f"agent_dashboard_{int(time.time())}.svg")
        self.notify("Screenshot saved")
    
    def send_step_update(self, step: StepInfo) -> None:
        """Send a step update from the agent."""
        self.update_queue.put({"type": "step", "step": step})
    
    def send_log(self, message: str) -> None:
        """Send a log message."""
        self.update_queue.put({"type": "log", "message": message})
    
    def send_state_update(self, state: AgentState) -> None:
        """Send a full state update."""
        self.update_queue.put({"type": "state", "state": state})


def create_dashboard(agent_state: AgentState | None = None) -> AgentDashboard | None:
    """Create and return a dashboard instance."""
    if not TEXTUAL_AVAILABLE:
        return None
    
    dashboard = AgentDashboard()
    if agent_state:
        dashboard.agent_state = agent_state
    return dashboard


def run_dashboard(agent_state: AgentState | None = None) -> None:
    """Run the dashboard (blocking)."""
    if not TEXTUAL_AVAILABLE:
        print("Textual not available. Install: pip install textual", file=sys.stderr)
        return
    
    dashboard = create_dashboard(agent_state)
    if dashboard:
        dashboard.run()


# Integration with autopilot for automatic dashboard updates
class DashboardMonitor:
    """Monitor that connects autopilot to the TUI dashboard."""
    
    def __init__(self, dashboard: AgentDashboard):
        self.dashboard = dashboard
        self._step_start_times: dict[int, float] = {}
    
    def on_step_start(self, step_number: int, command: str, danger: str = "") -> None:
        """Called when a step starts."""
        step = StepInfo(
            number=step_number,
            command=command,
            status="running",
            danger_level=danger,
        )
        self._step_start_times[step_number] = time.time()
        self.dashboard.send_step_update(step)
    
    def on_step_complete(self, step_number: int, output: str, exit_code: int, ok: bool) -> None:
        """Called when a step completes."""
        start_time = self._step_start_times.pop(step_number, time.time())
        duration = time.time() - start_time
        
        step = StepInfo(
            number=step_number,
            command="",  # Will be filled from existing step
            output=output[:500],
            status="ok" if ok else "failed",
            duration=duration,
            exit_code=exit_code,
        )
        self.dashboard.send_step_update(step)
    
    def on_step_blocked(self, step_number: int, command: str, reason: str) -> None:
        """Called when a step is blocked."""
        step = StepInfo(
            number=step_number,
            command=command,
            status="blocked",
            output=f"Blocked: {reason}",
        )
        self.dashboard.send_step_update(step)
    
    def on_log(self, message: str) -> None:
        """Send a log message."""
        self.dashboard.send_log(message)
    
    def on_state_change(self, state: AgentState) -> None:
        """Send state update."""
        self.dashboard.send_state_update(state)


if __name__ == "__main__":
    if not TEXTUAL_AVAILABLE:
        print("Textual not available. Install: pip install textual", file=sys.stderr)
        sys.exit(1)
    
    # Demo
    state = AgentState(
        goal="Demo: Create a Python script that prints hello world",
        status="running",
        model="opencode/gpt-4o-mini",
        provider="opencode",
        sandbox_backend="bwrap",
        sandbox_active=True,
    )
    
    # Add some demo steps
    state.steps = [
        StepInfo(1, "mkdir -p /tmp/demo", status="ok", duration=0.1, exit_code=0),
        StepInfo(2, "cat > /tmp/demo/hello.py << 'EOF'\nprint('Hello, World!')\nEOF", status="ok", duration=0.2, exit_code=0),
        StepInfo(3, "python3 /tmp/demo/hello.py", status="running", danger_level="none"),
        StepInfo(4, "ls -la /tmp/demo", status="pending"),
    ]
    
    run_dashboard(state)