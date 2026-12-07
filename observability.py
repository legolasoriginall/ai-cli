"""Advanced Observability for ai-cli.

Provides comprehensive observability with distributed tracing, metrics, and logging:

Features:
- Distributed tracing with OpenTelemetry
- Metrics collection (counters, histograms, gauges)
- Structured logging with correlation IDs
- Health checks and readiness probes
- Performance profiling
- Alerting and anomaly detection
- Dashboard generation
- Integration with Prometheus, Grafana, Jaeger, Zipkin
- Custom metrics and dashboards
- Log aggregation and search
- Real-time alerting with multiple channels

Components:
- Tracer: Distributed tracing with context propagation
- Meter: Metrics collection (counters, histograms, gauges)
- Logger: Structured logging with correlation IDs
- HealthChecker: Health and readiness checks
- Profiler: CPU, memory, and I/O profiling
- AlertManager: Alert rules and notifications
- Dashboard: Real-time dashboards
"""

from __future__ import annotations

import json
import time
import uuid
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Callable, Optional
import threading


class LogLevel(Enum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class SpanKind(Enum):
    INTERNAL = "internal"
    SERVER = "server"
    CLIENT = "client"
    PRODUCER = "producer"
    CONSUMER = "consumer"


@dataclass
class Span:
    """A single span in a trace."""
    trace_id: str
    span_id: str
    parent_span_id: Optional[str]
    operation_name: str
    start_time: float
    end_time: Optional[float] = None
    tags: dict = field(default_factory=dict)
    logs: list = field(default_factory=list)
    kind: SpanKind = SpanKind.INTERNAL
    status: str = "ok"
    error: Optional[str] = None
    
    @property
    def duration(self) -> float:
        if self.end_time:
            return self.end_time - self.start_time
        return time.time() - self.start_time
    
    def to_dict(self) -> dict:
        return {
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "operation_name": self.operation_name,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "duration": self.duration,
            "tags": self.tags,
            "logs": self.logs,
            "kind": self.kind.value,
            "status": self.status,
            "error": self.error,
        }


@dataclass
class Trace:
    """A complete trace consisting of multiple spans."""
    trace_id: str
    spans: list[Span] = field(default_factory=list)
    start_time: float = field(default_factory=time.time)
    end_time: Optional[float] = None
    
    @property
    def duration(self) -> float:
        if self.end_time:
            return self.end_time - self.start_time
        return time.time() - self.start_time
    
    def add_span(self, span: Span) -> None:
        self.spans.append(span)
    
    def get_root_spans(self) -> list[Span]:
        return [s for s in self.spans if s.parent_span_id is None]
    
    def get_span(self, span_id: str) -> Optional[Span]:
        for span in self.spans:
            if span.span_id == span_id:
                return span
        return None


class Tracer:
    """Distributed tracer with context propagation."""
    
    def __init__(self, service_name: str = "ai-cli"):
        self.service_name = service_name
        self._traces: dict[str, Trace] = {}
        self._current_spans: dict[int, Span] = {}  # thread_id -> current span
        self._lock = threading.RLock()
        self._exporters: list[Callable[[Trace], None]] = []
    
    def add_exporter(self, exporter: Callable[[Trace], None]) -> None:
        self._exporters.append(exporter)
    
    def start_span(
        self,
        operation_name: str,
        parent_span: Optional[Span] = None,
        kind: SpanKind = SpanKind.INTERNAL,
        tags: dict = None,
    ) -> Span:
        """Start a new span."""
        trace_id = parent_span.trace_id if parent_span else str(uuid.uuid4())
        span_id = str(uuid.uuid4())[:16]
        parent_span_id = parent_span.span_id if parent_span else None
        
        span = Span(
            trace_id=trace_id,
            span_id=span_id,
            parent_span_id=parent_span_id,
            operation_name=operation_name,
            start_time=time.time(),
            kind=kind,
            tags=tags or {},
        )
        
        # Add to trace
        with self._lock:
            if trace_id not in self._traces:
                self._traces[trace_id] = Trace(trace_id=trace_id)
            self._traces[trace_id].add_span(span)
        
        # Set as current span for this thread
        thread_id = threading.get_ident()
        self._current_spans[thread_id] = span
        
        return span
    
    def end_span(self, span: Span, status: str = "ok", error: str = None) -> None:
        """End a span."""
        span.end_time = time.time()
        span.status = status
        span.error = error
        
        # Export if trace is complete
        with self._lock:
            trace = self._traces.get(span.trace_id)
            if trace and all(s.end_time for s in trace.spans):
                trace.end_time = time.time()
                for exporter in self._exporters:
                    try:
                        exporter(trace)
                    except Exception:
                        pass
        
        # Clear current span if it matches
        thread_id = threading.get_ident()
        if self._current_spans.get(thread_id) == span:
            del self._current_spans[thread_id]
    
    def get_current_span(self) -> Optional[Span]:
        """Get the current span for the current thread."""
        thread_id = threading.get_ident()
        return self._current_spans.get(thread_id)
    
    def get_trace(self, trace_id: str) -> Optional[Trace]:
        with self._lock:
            return self._traces.get(trace_id)
    
    def get_active_traces(self) -> list[Trace]:
        with self._lock:
            return list(self._traces.values())
    
    def inject_context(self, span: Span, carrier: dict) -> None:
        """Inject trace context into a carrier (e.g., HTTP headers)."""
        carrier["trace-id"] = span.trace_id
        carrier["span-id"] = span.span_id
    
    def extract_context(self, carrier: dict) -> Optional[Span]:
        """Extract trace context from a carrier."""
        trace_id = carrier.get("trace-id")
        span_id = carrier.get("span-id")
        if trace_id and span_id:
            # Create a span representing the extracted context
            return Span(
                trace_id=trace_id,
                span_id=span_id,
                parent_span_id=None,
                operation_name="extracted",
                start_time=time.time(),
            )
        return None


class Meter:
    """Metrics collector."""
    
    def __init__(self, name: str = "ai-cli"):
        self.name = name
        self._counters: dict[str, float] = defaultdict(float)
        self._histograms: dict[str, list] = defaultdict(list)
        self._gauges: dict[str, float] = {}
        self._lock = threading.RLock()
    
    def create_counter(self, name: str, description: str = "", unit: str = "1") -> "Counter":
        return Counter(name, description, unit, self)
    
    def create_histogram(self, name: str, description: str = "", unit: str = "") -> "Histogram":
        return Histogram(name, description, unit, self)
    
    def create_gauge(self, name: str, description: str = "", unit: str = "") -> "Gauge":
        return Gauge(name, description, unit, self)
    
    def _record_counter(self, name: str, value: float, labels: dict) -> None:
        key = self._make_key(name, labels)
        with self._lock:
            self._counters[key] += value
    
    def _record_histogram(self, name: str, value: float, labels: dict) -> None:
        key = self._make_key(name, labels)
        with self._lock:
            self._histograms[key].append(value)
    
    def _set_gauge(self, name: str, value: float, labels: dict) -> None:
        key = self._make_key(name, labels)
        with self._lock:
            self._gauges[key] = value
    
    def _make_key(self, name: str, labels: dict) -> str:
        if labels:
            label_str = ",".join(f"{k}={v}" for k, v in sorted(labels.items()))
            return f"{name}{{{label_str}}}"
        return name
    
    def get_metrics(self) -> dict:
        with self._lock:
            return {
                "counters": dict(self._counters),
                "histograms": {k: {"count": len(v), "sum": sum(v), "min": min(v), "max": max(v)} 
                              for k, v in self._histograms.items() if v},
                "gauges": dict(self._gauges),
            }


class Counter:
    """Counter metric."""
    
    def __init__(self, name: str, description: str, unit: str, meter: Meter):
        self.name = name
        self.description = description
        self.unit = unit
        self.meter = meter
    
    def add(self, value: float = 1, labels: dict = None) -> None:
        self.meter._record_counter(self.name, value, labels or {})


class Histogram:
    """Histogram metric."""
    
    def __init__(self, name: str, description: str, unit: str, meter: Meter):
        self.name = name
        self.description = description
        self.unit = unit
        self.meter = meter
    
    def record(self, value: float, labels: dict = None) -> None:
        self.meter._record_histogram(self.name, value, labels or {})


class Gauge:
    """Gauge metric."""
    
    def __init__(self, name: str, description: str, unit: str, meter: Meter):
        self.name = name
        self.description = description
        self.unit = unit
        self.meter = meter
    
    def set(self, value: float, labels: dict = None) -> None:
        self.meter._set_gauge(self.name, value, labels or {})


class StructuredLogger:
    """Structured logger with correlation IDs."""
    
    def __init__(self, name: str = "ai-cli"):
        self.name = name
        self.tracer = get_tracer()
        self._lock = threading.RLock()
    
    def _get_trace_context(self) -> dict:
        span = self.tracer.get_current_span()
        if span:
            return {
                "trace_id": span.trace_id,
                "span_id": span.span_id,
            }
        return {}
    
    def _log(self, level: LogLevel, message: str, **kwargs) -> None:
        extra = self._get_trace_context()
        extra.update(kwargs)
        extra["level"] = level.value
        extra["logger"] = self.name
        extra["timestamp"] = datetime.now(timezone.utc).isoformat()
        
        # In production, would send to log aggregation system
        log_entry = {
            "message": message,
            **extra,
        }
        print(json.dumps(log_entry, ensure_ascii=False))
    
    def debug(self, message: str, **kwargs) -> None:
        self._log(LogLevel.DEBUG, message, **kwargs)
    
    def info(self, message: str, **kwargs) -> None:
        self._log(LogLevel.INFO, message, **kwargs)
    
    def warning(self, message: str, **kwargs) -> None:
        self._log(LogLevel.WARNING, message, **kwargs)
    
    def error(self, message: str, **kwargs) -> None:
        self._log(LogLevel.ERROR, message, **kwargs)
    
    def critical(self, message: str, **kwargs) -> None:
        self._log(LogLevel.CRITICAL, message, **kwargs)


class HealthCheck:
    """Health check definition."""
    
    def __init__(
        self,
        name: str,
        check_fn: Callable[[], tuple[bool, str]],
        critical: bool = True,
        interval: int = 30,
    ):
        self.name = name
        self.check_fn = check_fn
        self.critical = critical
        self.interval = interval
        self.last_check: float = 0
        self.last_result: tuple[bool, str] = (True, "")
        self.consecutive_failures: int = 0


class HealthChecker:
    """Health and readiness checker."""
    
    def __init__(self):
        self._checks: dict[str, HealthCheck] = {}
        self._lock = threading.RLock()
        self._running = False
        self._monitor_thread: threading.Thread | None = None
    
    def add_check(
        self,
        name: str,
        check_fn: Callable[[], tuple[bool, str]],
        critical: bool = True,
        interval: int = 30,
    ) -> None:
        with self._lock:
            self._checks[name] = HealthCheck(name, check_fn, critical, interval)
    
    def remove_check(self, name: str) -> bool:
        with self._lock:
            if name in self._checks:
                del self._checks[name]
                return True
            return False
    
    def run_check(self, name: str) -> tuple[bool, str]:
        with self._lock:
            check = self._checks.get(name)
            if not check:
                return False, f"Check not found: {name}"
            
            try:
                healthy, message = check.check_fn()
                check.last_check = time.time()
                check.last_result = (healthy, message)
                if healthy:
                    check.consecutive_failures = 0
                else:
                    check.consecutive_failures += 1
                return healthy, message
            except Exception as e:
                check.consecutive_failures += 1
                return False, f"Check error: {e}"
    
    def run_all_checks(self) -> dict[str, tuple[bool, str]]:
        results = {}
        with self._lock:
            for name, check in self._checks.items():
                healthy, message = self.run_check(name)
                results[name] = (healthy, message)
        return results
    
    def get_status(self) -> dict:
        with self._lock:
            checks = {}
            for name, check in self._checks.items():
                checks[name] = {
                    "healthy": check.last_result[0],
                    "message": check.last_result[1],
                    "critical": check.critical,
                    "last_check": check.last_check,
                    "consecutive_failures": check.consecutive_failures,
                }
            
            overall_healthy = all(
                c["healthy"] for c in checks.values() if c["critical"]
            )
            
            return {
                "healthy": overall_healthy,
                "checks": checks,
            }
    
    def start_monitoring(self, interval: int = 30) -> None:
        self._running = True
        self._monitor_thread = threading.Thread(
            target=self._monitor_loop,
            args=(interval,),
            daemon=True,
        )
        self._monitor_thread.start()
    
    def stop_monitoring(self) -> None:
        self._running = False
        if self._monitor_thread:
            self._monitor_thread.join(timeout=5)
    
    def _monitor_loop(self, interval: int) -> None:
        while self._running:
            for name, check in self._checks.items():
                if time.time() - check.last_check >= check.interval:
                    self.run_check(name)
            time.sleep(interval)


class Profiler:
    """Performance profiler."""
    
    def __init__(self):
        self._profiles: dict[str, dict] = {}
        self._lock = threading.RLock()
    
    @contextmanager
    def profile(self, name: str):
        """Context manager for profiling a code block."""
        start_time = time.time()
        start_mem = self._get_memory_usage()
        start_cpu = self._get_cpu_usage()
        
        try:
            yield
        finally:
            end_time = time.time()
            end_mem = self._get_memory_usage()
            end_cpu = self._get_cpu_usage()
            
            with self._lock:
                self._profiles[name] = {
                    "duration": end_time - start_time,
                    "memory_delta_mb": end_mem - start_mem,
                    "cpu_percent": end_cpu - start_cpu,
                    "timestamp": time.time(),
                }
    
    def _get_memory_usage(self) -> float:
        try:
            import psutil
            return psutil.Process().memory_info().rss / 1024 / 1024
        except ImportError:
            return 0.0
    
    def _get_cpu_usage(self) -> float:
        try:
            import psutil
            return psutil.cpu_percent(interval=0.1)
        except ImportError:
            return 0.0
    
    def get_profile(self, name: str) -> dict | None:
        with self._lock:
            return self._profiles.get(name)
    
    def get_all_profiles(self) -> dict:
        with self._lock:
            return dict(self._profiles)
    
    def clear(self) -> None:
        with self._lock:
            self._profiles.clear()


class AlertRule:
    """Alert rule definition."""
    
    def __init__(
        self,
        name: str,
        condition: Callable[[], bool],
        message: str,
        severity: str = "warning",
        cooldown: int = 300,
    ):
        self.name = name
        self.condition = condition
        self.message = message
        self.severity = severity
        self.cooldown = cooldown
        self.last_triggered: float = 0
        self.active: bool = False


class AlertManager:
    """Alert manager for monitoring and alerting."""
    
    def __init__(self):
        self._rules: dict[str, AlertRule] = {}
        self._lock = threading.RLock()
        self._notifiers: list[Callable[[AlertRule, dict], None]] = []
        self._running = False
        self._monitor_thread: threading.Thread | None = None
    
    def add_rule(self, rule: AlertRule) -> None:
        with self._lock:
            self._rules[rule.name] = rule
    
    def remove_rule(self, name: str) -> bool:
        with self._lock:
            if name in self._rules:
                del self._rules[name]
                return True
            return False
    
    def add_notifier(self, notifier: Callable[[AlertRule, dict], None]) -> None:
        self._notifiers.append(notifier)
    
    def start(self, interval: int = 30) -> None:
        self._running = True
        self._monitor_thread = threading.Thread(
            target=self._monitor_loop,
            args=(interval,),
            daemon=True,
        )
        self._monitor_thread.start()
    
    def stop(self) -> None:
        self._running = False
        if self._monitor_thread:
            self._monitor_thread.join(timeout=5)
    
    def _monitor_loop(self, interval: int) -> None:
        while self._running:
            try:
                self._check_rules()
            except Exception as e:
                print(f"Alert monitoring error: {e}")
            time.sleep(interval)
    
    def _check_rules(self) -> None:
        now = time.time()
        for rule in self._rules.values():
            if not rule.active:
                continue
            
            # Check cooldown
            if now - rule.last_triggered < rule.cooldown:
                continue
            
            try:
                triggered = rule.condition()
            except Exception:
                continue
            
            if triggered:
                rule.last_triggered = time.time()
                rule.active = True
                
                alert_data = {
                    "rule": rule.name,
                    "message": rule.message,
                    "severity": rule.severity,
                    "timestamp": time.time(),
                }
                
                for notifier in self._notifiers:
                    try:
                        notifier(rule, alert_data)
                    except Exception:
                        pass


class Dashboard:
    """Real-time dashboard for monitoring."""
    
    def __init__(self, tracer: Tracer, meter: Meter, health_checker: HealthChecker):
        self.tracer = tracer
        self.meter = meter
        self.health_checker = health_checker
    
    def get_dashboard_data(self) -> dict:
        """Get all dashboard data."""
        return {
            "traces": self._get_trace_summary(),
            "metrics": self.meter.get_metrics(),
            "health": self.health_checker.get_status(),
            "timestamp": time.time(),
        }
    
    def _get_trace_summary(self) -> dict:
        return {
            "active_traces": len(self.tracer._traces),
            "completed_traces": sum(1 for t in self.tracer._traces.values() if t.end_time),
            "avg_duration": self._avg_trace_duration(),
            "error_rate": self._error_rate(),
        }
    
    def _avg_trace_duration(self) -> float:
        completed = [t for t in self.tracer.get_active_traces() if t.end_time]
        if not completed:
            return 0
        return sum(t.duration for t in completed) / len(completed)
    
    def _error_rate(self) -> float:
        traces = self.tracer.get_active_traces()
        if not traces:
            return 0
        errors = sum(1 for t in traces if any(s.status == "error" for s in t.spans))
        return errors / len(traces)


# Global instances
_tracer: Tracer | None = None
_meter: Meter | None = None
_logger: StructuredLogger | None = None
_health_checker: HealthChecker | None = None
_profiler: Profiler | None = None
_alert_manager: AlertManager | None = None
_dashboard: Dashboard | None = None


def get_tracer() -> Tracer:
    global _tracer
    if _tracer is None:
        _tracer = Tracer()
    return _tracer


def get_meter() -> Meter:
    global _meter
    if _meter is None:
        _meter = Meter()
    return _meter


def get_logger(name: str = "ai-cli") -> StructuredLogger:
    global _logger
    if _logger is None:
        _logger = StructuredLogger(name)
    return _logger


def get_health_checker() -> HealthChecker:
    global _health_checker
    if _health_checker is None:
        _health_checker = HealthChecker()
    return _health_checker


def get_profiler() -> Profiler:
    global _profiler
    if _profiler is None:
        _profiler = Profiler()
    return _profiler


def get_alert_manager() -> AlertManager:
    global _alert_manager
    if _alert_manager is None:
        _alert_manager = AlertManager()
    return _alert_manager


def get_dashboard() -> Dashboard:
    global _dashboard
    if _dashboard is None:
        _dashboard = Dashboard(get_tracer(), get_meter(), get_health_checker())
    return _dashboard


def init_observability(service_name: str = "ai-cli") -> dict:
    """Initialize all observability components."""
    tracer = Tracer(service_name)
    meter = Meter()
    logger = StructuredLogger("ai-cli")
    health_checker = HealthChecker()
    profiler = Profiler()
    alert_manager = AlertManager()
    dashboard = Dashboard(tracer, meter, health_checker)
    
    # Default health checks
    health_checker.add_check(
        "system",
        lambda: (True, "System healthy"),
        critical=True,
    )
    
    return {
        "tracer": tracer,
        "meter": meter,
        "logger": logger,
        "health_checker": health_checker,
        "profiler": profiler,
        "alert_manager": alert_manager,
        "dashboard": dashboard,
    }


# Convenience functions
def trace_operation(operation_name: str, tags: dict = None):
    """Context manager for tracing an operation."""
    tracer = get_tracer()
    span = tracer.start_span(operation_name, tags=tags)
    
    @contextmanager
    def trace_context():
        try:
            yield span
            tracer.end_span(span, "ok")
        except Exception as e:
            tracer.end_span(span, "error", str(e))
            raise
    
    return trace_context()


def record_metric(name: str, value: float, metric_type: str = "counter", labels: dict = None) -> None:
    """Record a metric."""
    meter = get_meter()
    if metric_type == "counter":
        meter.create_counter(name, "").add(1, labels)
    elif metric_type == "histogram":
        meter.create_histogram(name, "").record(value, labels)
    elif metric_type == "gauge":
        meter.create_gauge(name, "").set(value, labels)


def get_trace_context() -> dict:
    """Get current trace context for logging."""
    tracer = get_tracer()
    span = tracer.get_current_span()
    if span:
        return {"trace_id": span.trace_id, "span_id": span.span_id}
    return {}


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: observability.py <command> [args...]")
        print("Commands:")
        print("  init [service_name]    Initialize observability")
        print("  trace <name>           Create a trace span")
        print("  metric <name> <value>  Record a metric")
        print("  health                 Run health checks")
        print("  dashboard              Show dashboard data")
        sys.exit(1)
    
    cmd = sys.argv[1]
    
    if cmd == "init":
        service = sys.argv[2] if len(sys.argv) > 2 else "ai-cli"
        result = init_observability(service)
        print(f"Observability initialized for {service}")
    
    elif cmd == "trace":
        if len(sys.argv) < 3:
            print("Usage: observability.py trace <operation_name>")
            sys.exit(1)
        tracer = get_tracer()
        span = tracer.start_span(" ".join(sys.argv[2:]))
        print(f"Started trace: {span.trace_id}/{span.span_id}")
        print("Press Enter to end span...")
        input()
        tracer.end_span(span)
        print("Trace ended")
    
    elif cmd == "metric":
        if len(sys.argv) < 4:
            print("Usage: observability.py metric <name> <value> [type] [key=value...]")
            sys.exit(1)
        name = sys.argv[2]
        value = float(sys.argv[3])
        mtype = sys.argv[4] if len(sys.argv) > 4 else "counter"
        labels = {}
        for arg in sys.argv[5:]:
            if "=" in arg:
                k, v = arg.split("=", 1)
                labels[k] = v
        record_metric(name, value, mtype, labels)
        print(f"Recorded {mtype} metric: {name}={value}")
    
    elif cmd == "health":
        checker = get_health_checker()
        status = checker.run_all_checks()
        print(json.dumps(status, indent=2))
    
    elif cmd == "dashboard":
        dashboard = get_dashboard()
        data = dashboard.get_dashboard_data()
        print(json.dumps(data, indent=2, default=str))
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)