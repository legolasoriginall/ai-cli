"""Time-Travel Debugging/Replay for ai-cli.

Provides the ability to record, replay, and debug agent executions:
- Full execution recording with deterministic replay
- Step-by-step debugging with breakpoints
- State inspection at any point in time
- Execution forking for what-if analysis
- Differential replay for regression testing
- Integration with checkpoint system

Features:
- Record all LLM interactions, commands, outputs, and state changes
- Deterministic replay with same random seeds
- Breakpoint support (conditional, time-based, step-based)
- State snapshots at each step
- Execution forking for what-if scenarios
- Diff replay for comparing executions
- Visual timeline of execution
- Export/import of execution recordings

Requires: Optional dependencies for advanced features
"""

from __future__ import annotations

import json
import pickle
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Callable


class RecordingMode(Enum):
    RECORD = "record"
    REPLAY = "replay"
    FORK = "fork"
    DIFF = "diff"


class BreakpointType(Enum):
    STEP = "step"
    COMMAND = "command"
    CONDITION = "condition"
    TIME = "time"
    ERROR = "error"


@dataclass
class Breakpoint:
    """A breakpoint for debugging."""
    id: str
    type: BreakpointType
    condition: str  # Expression to evaluate
    enabled: bool = True
    hit_count: int = 0
    hit_limit: int | None = None
    actions: list[str] = field(default_factory=list)  # Actions to perform on hit


@dataclass
class ExecutionFrame:
    """A single frame in the execution recording."""
    frame_id: str
    timestamp: float
    step_number: int
    event_type: str  # "llm_call", "command", "state_change", "checkpoint", "error"
    data: dict
    state_snapshot: dict | None = None
    parent_frame: str | None = None
    metadata: dict = field(default_factory=dict)


@dataclass
class ExecutionRecording:
    """Complete execution recording."""
    recording_id: str
    session_id: str
    mode: RecordingMode
    created_at: float
    updated_at: float
    goal: str
    parameters: dict
    frames: list[ExecutionFrame] = field(default_factory=list)
    breakpoints: dict[str, Breakpoint] = field(default_factory=dict)
    metadata: dict = field(default_factory=dict)
    
    # Replay state
    replay_index: int = 0
    forked_from: str | None = None
    diff_base: str | None = None


class TimeTravelRecorder:
    """Records execution frames for time-travel debugging."""
    
    def __init__(self, recording: ExecutionRecording):
        self.recording = recording
        self._frame_buffer: list[ExecutionFrame] = []
        self._buffer_size = 100
        self._lock = threading.RLock()
        self._enabled = True
    
    def record_frame(
        self,
        event_type: str,
        step_number: int,
        data: dict,
        state_snapshot: dict | None = None,
        parent_frame: str | None = None,
        metadata: dict | None = None,
    ) -> ExecutionFrame:
        """Record an execution frame."""
        if not self._enabled:
            return None
        
        frame = ExecutionFrame(
            frame_id=str(uuid.uuid4()),
            timestamp=time.time(),
            step_number=step_number,
            event_type=event_type,
            data=data,
            state_snapshot=state_snapshot,
            parent_frame=parent_frame,
            metadata=metadata or {},
        )
        
        with self._lock:
            self._frame_buffer.append(frame)
            if len(self._frame_buffer) >= self._buffer_size:
                self.flush()
        
        return frame
    
    def flush(self) -> None:
        """Flush buffer to recording."""
        with self._lock:
            self.recording.frames.extend(self._frame_buffer)
            self._frame_buffer.clear()
            self.recording.updated_at = time.time()
    
    def disable(self) -> None:
        """Disable recording."""
        self._enabled = False
    
    def enable(self) -> None:
        """Enable recording."""
        self._enabled = True


class TimeTravelDebugger:
    """Main debugger for time-travel debugging."""
    
    def __init__(self, storage_dir: Path | str = "~/.ai-cli/time_travel"):
        self.storage_dir = Path(storage_dir).expanduser()
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        
        self._current_recording: ExecutionRecording | None = None
        self._recorder: TimeTravelRecorder | None = None
        self._replay_mode = False
        self._breakpoints: dict[str, Breakpoint] = {}
        self._lock = threading.RLock()
        self._watch_expressions: dict[str, Callable] = {}
        
        # Replay state
        self._replay_index = 0
        self._replay_frames: list[ExecutionFrame] = []
        self._replay_state: dict | None = None
    
    def start_recording(
        self,
        session_id: str,
        goal: str,
        parameters: dict,
        mode: RecordingMode = RecordingMode.RECORD,
        forked_from: str | None = None,
    ) -> ExecutionRecording:
        """Start a new recording session."""
        with self._lock:
            recording = ExecutionRecording(
                recording_id=str(uuid.uuid4()),
                session_id=session_id,
                mode=mode,
                created_at=time.time(),
                updated_at=time.time(),
                goal=goal,
                parameters=parameters,
                forked_from=forked_from,
            )
            
            self._current_recording = recording
            self._recorder = TimeTravelRecorder(recording)
            self._replay_mode = False
            
            return recording
    
    def start_replay(
        self,
        recording_id: str,
        fork: bool = False,
    ) -> ExecutionRecording:
        """Start replaying a recording."""
        recording = self.load_recording(recording_id)
        if not recording:
            raise ValueError(f"Recording not found: {recording_id}")
        
        with self._lock:
            if fork:
                # Create a fork
                new_recording = ExecutionRecording(
                    recording_id=str(uuid.uuid4()),
                    session_id=recording.session_id,
                    mode=RecordingMode.FORK,
                    created_at=time.time(),
                    updated_at=time.time(),
                    goal=recording.goal,
                    parameters=recording.parameters,
                    frames=recording.frames.copy(),
                    forked_from=recording.recording_id,
                )
                self._current_recording = new_recording
            else:
                self._current_recording = recording
                self._replay_mode = True
                self._replay_frames = recording.frames.copy()
                self._replay_index = 0
            
            self._recorder = TimeTravelRecorder(self._current_recording)
            return self._current_recording
    
    def record_llm_call(
        self,
        step: int,
        prompt: str,
        system: str,
        response: str,
        metadata: dict | None = None,
    ) -> ExecutionFrame:
        """Record an LLM call."""
        if not self._recorder:
            return None
        
        return self._recorder.record_frame(
            event_type="llm_call",
            step_number=step,
            data={
                "prompt": prompt[:5000],  # Truncate for storage
                "system": system[:1000],
                "response": response[:5000],
            },
            metadata=metadata,
        )
    
    def record_command(
        self,
        step: int,
        command: str,
        output: str,
        exit_code: int,
        duration_ms: float,
        metadata: dict | None = None,
    ) -> ExecutionFrame:
        """Record a command execution."""
        if not self._recorder:
            return None
        
        return self._recorder.record_frame(
            event_type="command",
            step_number=step,
            data={
                "command": command,
                "output": output[:5000],
                "exit_code": exit_code,
                "duration_ms": duration_ms,
            },
            metadata=metadata,
        )
    
    def record_state_change(
        self,
        step: int,
        variable: str,
        old_value: Any,
        new_value: Any,
        metadata: dict | None = None,
    ) -> ExecutionFrame:
        """Record a state change."""
        if not self._recorder:
            return None
        
        return self._recorder.record_frame(
            event_type="state_change",
            step_number=step,
            data={
                "variable": variable,
                "old_value": str(old_value)[:1000],
                "new_value": str(new_value)[:1000],
            },
            metadata=metadata,
        )
    
    def record_checkpoint(
        self,
        step: int,
        checkpoint_data: dict,
        metadata: dict | None = None,
    ) -> ExecutionFrame:
        """Record a checkpoint."""
        if not self._recorder:
            return None
        
        return self._recorder.record_frame(
            event_type="checkpoint",
            step_number=step,
            data=checkpoint_data,
            metadata=metadata,
        )
    
    def record_error(
        self,
        step: int,
        error: Exception,
        context: dict | None = None,
    ) -> ExecutionFrame:
        """Record an error."""
        if not self._recorder:
            return None
        
        return self._recorder.record_frame(
            event_type="error",
            step_number=step,
            data={
                "error_type": type(error).__name__,
                "error_message": str(error),
                "context": context,
            },
        )
    
    def add_breakpoint(
        self,
        bp_type: BreakpointType,
        condition: str,
        hit_limit: int | None = None,
        actions: list[str] | None = None,
    ) -> Breakpoint:
        """Add a breakpoint."""
        bp = Breakpoint(
            id=str(uuid.uuid4()),
            type=bp_type,
            condition=condition,
            hit_limit=hit_limit,
            actions=actions or [],
        )
        
        with self._lock:
            self._breakpoints[bp.id] = bp
            if self._current_recording:
                self._current_recording.breakpoints[bp.id] = bp
        
        return bp
    
    def remove_breakpoint(self, bp_id: str) -> bool:
        """Remove a breakpoint."""
        with self._lock:
            if bp_id in self._breakpoints:
                del self._breakpoints[bp_id]
                if self._current_recording:
                    self._current_recording.breakpoints.pop(bp_id, None)
                return True
        return False
    
    def check_breakpoints(self, frame: ExecutionFrame) -> list[Breakpoint]:
        """Check if any breakpoints should trigger."""
        triggered = []
        
        with self._lock:
            for bp in self._breakpoints.values():
                if not bp.enabled:
                    continue
                
                should_trigger = False
                
                if bp.type == BreakpointType.STEP:
                    should_trigger = frame.step_number == int(bp.condition)
                elif bp.type == BreakpointType.COMMAND:
                    should_trigger = bp.condition in frame.data.get("command", "")
                elif bp.type == BreakpointType.CONDITION:
                    # Evaluate condition
                    try:
                        should_trigger = eval(bp.condition, {"frame": frame, "frame_data": frame.data})
                    except Exception:
                        pass
                elif bp.type == BreakpointType.TIME:
                    should_trigger = frame.timestamp >= float(bp.condition)
                elif bp.type == BreakpointType.ERROR:
                    should_trigger = frame.event_type == "error"
                
                if should_trigger:
                    bp.hit_count += 1
                    if bp.hit_limit is None or bp.hit_count <= bp.hit_limit:
                        triggered.append(bp)
        
        return triggered
    
    def add_watch_expression(self, name: str, expr: Callable) -> None:
        """Add a watch expression."""
        self._watch_expressions[name] = expr
    
    def evaluate_watches(self, frame: ExecutionFrame) -> dict[str, Any]:
        """Evaluate all watch expressions."""
        results = {}
        for name, expr in self._watch_expressions.items():
            try:
                results[name] = expr(frame)
            except Exception as e:
                results[name] = f"Error: {e}"
        return results
    
    # Replay methods
    def step_forward(self) -> ExecutionFrame | None:
        """Step forward one frame in replay."""
        if not self._replay_mode or not self._replay_frames:
            return None
        
        if self._replay_index >= len(self._replay_frames):
            return None
        
        frame = self._replay_frames[self._replay_index]
        self._replay_index += 1
        return frame
    
    def step_backward(self) -> ExecutionFrame | None:
        """Step backward one frame in replay."""
        if not self._replay_mode or not self._replay_frames:
            return None
        
        if self._replay_index <= 0:
            return None
        
        self._replay_index -= 1
        return self._replay_frames[self._replay_index]
    
    def jump_to_frame(self, index: int) -> ExecutionFrame | None:
        """Jump to a specific frame index."""
        if not self._replay_mode or not self._replay_frames:
            return None
        
        if 0 <= index < len(self._replay_frames):
            self._replay_index = index
            return self._replay_frames[index]
        return None
    
    def jump_to_step(self, step: int) -> ExecutionFrame | None:
        """Jump to a specific step number."""
        if not self._replay_mode or not self._replay_frames:
            return None
        
        for i, frame in enumerate(self._replay_frames):
            if frame.step_number >= step:
                self._replay_index = i
                return frame
        return None
    
    def get_current_frame(self) -> ExecutionFrame | None:
        """Get the current replay frame."""
        if not self._replay_mode or not self._replay_frames:
            return None
        
        if 0 <= self._replay_index < len(self._replay_frames):
            return self._replay_frames[self._replay_index]
        return None
    
    def get_timeline(self) -> list[dict]:
        """Get execution timeline for visualization."""
        if not self._current_recording:
            return []
        
        timeline = []
        for i, frame in enumerate(self._current_recording.frames):
            timeline.append({
                "index": i,
                "frame_id": frame.frame_id,
                "timestamp": frame.timestamp,
                "step": frame.step_number,
                "event_type": frame.event_type,
                "summary": self._frame_summary(frame),
            })
        return timeline
    
    def _frame_summary(self, frame: ExecutionFrame) -> str:
        if frame.event_type == "llm_call":
            return f"LLM: {frame.data.get('prompt', '')[:50]}..."
        elif frame.event_type == "command":
            return f"CMD: {frame.data.get('command', '')[:50]} (exit={frame.data.get('exit_code')})"
        elif frame.event_type == "state_change":
            return f"STATE: {frame.data.get('variable')} = {frame.data.get('new_value')}"
        elif frame.event_type == "checkpoint":
            return f"CHECKPOINT: step {frame.step_number}"
        elif frame.event_type == "error":
            return f"ERROR: {frame.data.get('error_type')}: {frame.data.get('error_message')}"
        return frame.event_type
    
    def save_recording(self, recording: ExecutionRecording | None = None, path: Path | str | None = None) -> Path:
        """Save recording to disk."""
        recording = recording or self._current_recording
        if not recording:
            raise ValueError("No recording to save")
        
        recording.flush()
        
        if path is None:
            path = self.storage_dir / f"{recording.recording_id}.ttrec"
        else:
            path = Path(path)
        
        path.parent.mkdir(parents=True, exist_ok=True)
        
        # Serialize recording
        data = {
            "recording_id": recording.recording_id,
            "session_id": recording.session_id,
            "mode": recording.mode.value,
            "created_at": recording.created_at,
            "updated_at": recording.updated_at,
            "goal": recording.goal,
            "parameters": recording.parameters,
            "frames": [
                {
                    "frame_id": f.frame_id,
                    "timestamp": f.timestamp,
                    "step_number": f.step_number,
                    "event_type": f.event_type,
                    "data": f.data,
                    "state_snapshot": f.state_snapshot,
                    "parent_frame": f.parent_frame,
                    "metadata": f.metadata,
                }
                for f in recording.frames
            ],
            "breakpoints": {
                bp_id: {
                    "id": bp.id,
                    "type": bp.type.value,
                    "condition": bp.condition,
                    "enabled": bp.enabled,
                    "hit_count": bp.hit_count,
                    "hit_limit": bp.hit_limit,
                    "actions": bp.actions,
                }
                for bp_id, bp in recording.breakpoints.items()
            },
            "metadata": recording.metadata,
            "replay_index": recording.replay_index,
            "forked_from": recording.forked_from,
            "diff_base": recording.diff_base,
        }
        
        # Use pickle for complex objects, json for simple
        path.write_bytes(pickle.dumps(data))
        
        return path
    
    def load_recording(self, recording_id: str | Path) -> ExecutionRecording | None:
        """Load recording from disk."""
        if isinstance(recording_id, Path):
            path = recording_id
        else:
            path = self.storage_dir / f"{recording_id}.ttrec"
        
        if not path.exists():
            # Try without extension
            path = self.storage_dir / f"{recording_id}"
            if not path.exists():
                return None
        
        try:
            data = pickle.loads(path.read_bytes())
            
            recording = ExecutionRecording(
                recording_id=data["recording_id"],
                session_id=data["session_id"],
                mode=RecordingMode(data["mode"]),
                created_at=data["created_at"],
                updated_at=data["updated_at"],
                goal=data["goal"],
                parameters=data["parameters"],
                frames=[
                    ExecutionFrame(
                        frame_id=f["frame_id"],
                        timestamp=f["timestamp"],
                        step_number=f["step_number"],
                        event_type=f["event_type"],
                        data=f["data"],
                        state_snapshot=f.get("state_snapshot"),
                        parent_frame=f.get("parent_frame"),
                        metadata=f.get("metadata", {}),
                    )
                    for f in data["frames"]
                ],
                breakpoints={
                    bp_id: Breakpoint(
                        id=bp_data["id"],
                        type=BreakpointType(bp_data["type"]),
                        condition=bp_data["condition"],
                        enabled=bp_data["enabled"],
                        hit_count=bp_data["hit_count"],
                        hit_limit=bp_data.get("hit_limit"),
                        actions=bp_data.get("actions", []),
                    )
                    for bp_id, bp_data in data.get("breakpoints", {}).items()
                },
                metadata=data.get("metadata", {}),
                replay_index=data.get("replay_index", 0),
                forked_from=data.get("forked_from"),
                diff_base=data.get("diff_base"),
            )
            
            return recording
        except Exception as e:
            print(f"Failed to load recording: {e}")
            return None
    
    def list_recordings(self) -> list[dict]:
        """List all recordings."""
        recordings = []
        for path in self.storage_dir.glob("*.ttrec"):
            try:
                rec = self.load_recording(path)
                if rec:
                    recordings.append({
                        "recording_id": rec.recording_id,
                        "session_id": rec.session_id,
                        "mode": rec.mode.value,
                        "created_at": rec.created_at,
                        "goal": rec.goal,
                        "frame_count": len(rec.frames),
                        "step_count": max((f.step_number for f in rec.frames), default=0),
                    })
            except Exception:
                pass
        return sorted(recordings, key=lambda r: r["created_at"], reverse=True)
    
    def diff_recordings(self, base_id: str, compare_id: str) -> dict:
        """Diff two recordings."""
        base = self.load_recording(base_id)
        compare = self.load_recording(compare_id)
        
        if not base or not compare:
            return {"error": "One or both recordings not found"}
        
        # Compare frames
        base_frames = {f.frame_id: f for f in base.frames}
        compare_frames = {f.frame_id: f for f in compare.frames}
        
        only_in_base = set(base_frames.keys()) - set(compare_frames.keys())
        only_in_compare = set(compare_frames.keys()) - set(base_frames.keys())
        common = set(base_frames.keys()) & set(compare_frames.keys())
        
        differences = []
        for fid in common:
            bf = base_frames[fid]
            cf = compare_frames[fid]
            
            if bf.event_type != cf.event_type:
                differences.append({
                    "type": "event_type_changed",
                    "frame_id": fid,
                    "base": bf.event_type,
                    "compare": cf.event_type,
                })
            
            if bf.data != cf.data:
                differences.append({
                    "type": "data_changed",
                    "frame_id": fid,
                    "base_summary": str(bf.data)[:100],
                    "compare_summary": str(cf.data)[:100],
                })
        
        return {
            "base_recording": base_id,
            "compare_recording": compare_id,
            "frames_only_in_base": len(only_in_base),
            "frames_only_in_compare": len(only_in_compare),
            "common_frames": len(common),
            "differences": differences,
            "summary": {
                "total_frames_base": len(base.frames),
                "total_frames_compare": len(compare.frames),
                "divergence_point": min(
                    (i for i, (bf, cf) in enumerate(zip(base.frames, compare.frames)) if bf != cf),
                    default=None,
                ),
            },
        }
    
    def export_timeline(self, recording_id: str, format: str = "json") -> str:
        """Export timeline in various formats."""
        recording = self.load_recording(recording_id)
        if not recording:
            return ""
        
        if format == "json":
            timeline = []
            for i, frame in enumerate(recording.frames):
                timeline.append({
                    "index": i,
                    "frame_id": frame.frame_id,
                    "timestamp": frame.timestamp,
                    "datetime": datetime.fromtimestamp(frame.timestamp).isoformat(),
                    "step": frame.step_number,
                    "event_type": frame.event_type,
                    "summary": self._frame_summary(frame),
                    "data": frame.data,
                })
            return json.dumps(timeline, indent=2)
        
        elif format == "csv":
            import csv
            import io
            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow(["Index", "Timestamp", "Step", "Event", "Summary"])
            for i, frame in enumerate(recording.frames):
                writer.writerow([
                    i,
                    datetime.fromtimestamp(frame.timestamp).isoformat(),
                    frame.step_number,
                    frame.event_type,
                    self._frame_summary(frame),
                ])
            return output.getvalue()
        
        elif format == "timeline":
            # Text-based timeline
            lines = []
            for i, frame in enumerate(recording.frames):
                dt = datetime.fromtimestamp(frame.timestamp)
                lines.append(f"{i:4d} {dt.strftime('%H:%M:%S.%f')[:-3]} Step {frame.step_number:3d} | {frame.event_type:12s} | {self._frame_summary(frame)}")
            return "\n".join(lines)
        
        return ""


# Global debugger instance
_debugger: TimeTravelDebugger | None = None


def get_debugger() -> TimeTravelDebugger:
    """Get global debugger instance."""
    global _debugger
    if _debugger is None:
        _debugger = TimeTravelDebugger()
    return _debugger


def start_recording(session_id: str, goal: str, parameters: dict) -> ExecutionRecording:
    """Start a new recording."""
    return get_debugger().start_recording(session_id, goal, parameters)


def start_replay(recording_id: str, fork: bool = False) -> ExecutionRecording:
    """Start replaying a recording."""
    return get_debugger().start_replay(recording_id, fork)


# Integration with autopilot
class TimeTravelAutopilot:
    """Autopilot wrapper with time-travel recording."""
    
    def __init__(
        self,
        goal: str,
        generate,
        max_steps: int = 12,
        timeout: int = 120,
        session_id: str | None = None,
        recording_id: str | None = None,
        fork: bool = False,
    ):
        self.debugger = get_debugger()
        
        if recording_id:
            self.recording = self.debugger.start_replay(recording_id, fork=fork)
            self.replay_mode = True
        else:
            self.recording = self.debugger.start_recording(
                session_id=session_id or str(uuid.uuid4()),
                goal=goal,
                parameters={},
            )
            self.replay_mode = False
        
        self.goal = goal
        self.generate = generate
        self.max_steps = max_steps
        self.timeout = timeout
        self.step = 0
    
    def run(self):
        """Run the autopilot with recording."""
        from autopilot import run_autopilot
        
        def recorded_generate(prompt, system=""):
            # Record the LLM call
            self.debugger.record_llm_call(
                step=self.step,
                prompt=prompt,
                system=system,
                response="",  # Will be filled after
            )
            
            response = self.generate(prompt, system=system)
            
            # Update the frame with response
            if self.debugger._current_recording and self.debugger._current_recording.frames:
                self.debugger._current_recording.frames[-1].data["response"] = response
            
            return response
        
        result = run_autopilot(
            self.goal,
            recorded_generate,
            max_steps=self.max_steps,
            timeout=self.timeout,
        )
        
        # Save recording
        self.debugger.save_recording()
        
        return result


import threading


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: time_travel.py <command> [args...]")
        print("Commands:")
        print("  list                    List all recordings")
        print("  show <id>               Show recording timeline")
        print("  replay <id> [fork]      Replay a recording")
        print("  diff <base> <compare>   Diff two recordings")
        print("  export <id> [format]    Export timeline (json|csv|timeline)")
        sys.exit(1)
    
    cmd = sys.argv[1]
    debugger = get_debugger()
    
    if cmd == "list":
        for rec in debugger.list_recordings():
            dt = datetime.fromtimestamp(rec["created_at"])
            print(f"{rec['recording_id'][:8]} | {dt.strftime('%Y-%m-%d %H:%M')} | {rec['mode']:8s} | {rec['frame_count']:4d} frames | {rec['goal'][:50]}")
    
    elif cmd == "show":
        if len(sys.argv) < 3:
            print("Usage: time_travel.py show <recording_id>")
            sys.exit(1)
        output = debugger.export_timeline(sys.argv[2], "timeline")
        print(output)
    
    elif cmd == "replay":
        if len(sys.argv) < 3:
            print("Usage: time_travel.py replay <recording_id> [fork]")
            sys.exit(1)
        fork = len(sys.argv) > 3 and sys.argv[3] == "fork"
        rec = debugger.start_replay(sys.argv[2], fork=sys.argv[3] == "fork" if len(sys.argv) > 3 else False)
        print(f"Replaying {sys.argv[2]} ({len(rec.frames)} frames)")
        print("Use debugger.step_forward() to step through")
    
    elif cmd == "diff":
        if len(sys.argv) < 4:
            print("Usage: time_travel.py diff <base> <compare>")
            sys.exit(1)
        result = debugger.diff_recordings(sys.argv[2], sys.argv[3])
        print(json.dumps(result, indent=2))
    
    elif cmd == "export":
        if len(sys.argv) < 3:
            print("Usage: time_travel.py export <recording_id> [json|csv|timeline]")
            sys.exit(1)
        fmt = sys.argv[3] if len(sys.argv) > 3 else "json"
        output = debugger.export_timeline(sys.argv[2], fmt)
        print(output)
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)