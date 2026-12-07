"""OpenTelemetry Integration for ai-cli.

Provides comprehensive observability with:
- Distributed tracing (traces, spans)
- Metrics collection (counters, histograms, gauges)
- Structured logging with trace context
- Export to multiple backends (Jaeger, Zipkin, OTLP, Prometheus, Console)
- Auto-instrumentation for common libraries
- Custom span attributes for AI/agent operations
- Resource and service detection
- Sampling strategies

Requires: opentelemetry-api, opentelemetry-sdk, opentelemetry-exporter-*
"""

from __future__ import annotations

import atexit
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterator

# Check if OpenTelemetry is available
OTEL_AVAILABLE = False
try:
    from opentelemetry import trace, metrics
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import (
        BatchSpanProcessor,
        ConsoleSpanExporter,
    )
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import (
        PeriodicExportingMetricReader,
        ConsoleMetricExporter,
    )
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.semconv.resource import ResourceAttributes
    OTEL_AVAILABLE = True
except ImportError:
    pass


class TelemetryBackend(Enum):
    CONSOLE = "console"
    JAEGER = "jaeger"
    ZIPKIN = "zipkin"
    OTLP = "otlp"
    PROMETHEUS = "prometheus"


@dataclass
class TelemetryConfig:
    """Configuration for telemetry."""
    service_name: str = "ai-cli"
    service_version: str = "1.0.0"
    environment: str = "development"
    
    # Tracing
    enable_tracing: bool = True
    trace_sample_rate: float = 1.0
    trace_backend: TelemetryBackend = TelemetryBackend.CONSOLE
    jaeger_endpoint: str = "http://localhost:14268/api/traces"
    zipkin_endpoint: str = "http://localhost:9411/api/v2/spans"
    otlp_endpoint: str = "http://localhost:4317"
    
    # Metrics
    enable_metrics: bool = True
    metrics_interval: int = 60  # seconds
    metrics_backend: TelemetryBackend = TelemetryBackend.CONSOLE
    prometheus_port: int = 9090
    
    # Logging
    enable_logging: bool = True
    log_level: str = "INFO"
    
    # Resource attributes
    resource_attributes: dict[str, str] = field(default_factory=dict)


DEFAULT_CONFIG = TelemetryConfig()


class TelemetryManager:
    """Manages OpenTelemetry initialization and configuration."""
    
    def __init__(self, config: TelemetryConfig = DEFAULT_CONFIG):
        self.config = config
        self._tracer_provider = None
        self._meter_provider = None
        self._initialized = False
        self._lock = threading.Lock()
        
        # Custom meters and instruments
        self._meters: dict[str, Any] = {}
        self._counters: dict[str, Any] = {}
        self._histograms: dict[str, Any] = {}
        self._gauges: dict[str, Any] = {}
    
    def initialize(self) -> bool:
        """Initialize OpenTelemetry."""
        if not OTEL_AVAILABLE:
            print("OpenTelemetry not available. Install: pip install opentelemetry-api opentelemetry-sdk", file=sys.stderr)
            return False
        
        with self._lock:
            if self._initialized:
                return True
            
            try:
                # Create resource
                resource = self._create_resource()
                
                # Initialize tracing
                if self.config.enable_tracing:
                    self._init_tracing(resource)
                
                # Initialize metrics
                if self.config.enable_metrics:
                    self._init_metrics(resource)
                
                self._initialized = True
                print(f"[Telemetry] Initialized for service: {self.config.service_name}")
                return True
            except Exception as e:
                print(f"[Telemetry] Initialization failed: {e}", file=sys.stderr)
                return False
    
    def _create_resource(self):
        """Create OpenTelemetry resource."""
        attributes = {
            ResourceAttributes.SERVICE_NAME: self.config.service_name,
            ResourceAttributes.SERVICE_VERSION: self.config.service_version,
            ResourceAttributes.DEPLOYMENT_ENVIRONMENT: self.config.environment,
        }
        attributes.update(self.config.resource_attributes)
        return Resource.create(attributes)
    
    def _init_tracing(self, resource):
        """Initialize tracing."""
        from opentelemetry.trace import set_tracer_provider
        from opentelemetry.sdk.trace.sampling import TraceIdRatioBased
        
        provider = TracerProvider(
            resource=resource,
            sampler=TraceIdRatioBased(self.config.trace_sample_rate),
        )
        
        # Add span processor based on backend
        exporter = self._create_trace_exporter()
        if exporter:
            provider.add_span_processor(BatchSpanProcessor(exporter))
        
        set_tracer_provider(provider)
        self._tracer_provider = provider
    
    def _create_trace_exporter(self):
        """Create trace exporter based on backend."""
        if self.config.trace_backend == TelemetryBackend.CONSOLE:
            return ConsoleSpanExporter()
        elif self.config.trace_backend == TelemetryBackend.JAEGER:
            try:
                from opentelemetry.exporter.jaeger.proto.grpc import JaegerExporter
                return JaegerExporter(
                    endpoint=self.config.jaeger_endpoint,
                )
            except ImportError:
                print("[Telemetry] Jaeger exporter not available", file=sys.stderr)
        elif self.config.trace_backend == TelemetryBackend.ZIPKIN:
            try:
                from opentelemetry.exporter.zipkin import ZipkinExporter
                return ZipkinExporter(
                    endpoint=self.config.zipkin_endpoint,
                )
            except ImportError:
                print("[Telemetry] Zipkin exporter not available", file=sys.stderr)
        elif self.config.trace_backend == TelemetryBackend.OTLP:
            try:
                from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
                return OTLPSpanExporter(
                    endpoint=self.config.otlp_endpoint,
                )
            except ImportError:
                print("[Telemetry] OTLP exporter not available", file=sys.stderr)
        return None
    
    def _init_metrics(self, resource):
        """Initialize metrics."""
        from opentelemetry.metrics import set_meter_provider
        
        readers = []
        
        if self.config.metrics_backend == TelemetryBackend.CONSOLE:
            readers.append(PeriodicExportingMetricReader(
                ConsoleMetricExporter(),
                export_interval_millis=self.config.metrics_interval * 1000,
            ))
        elif self.config.metrics_backend == TelemetryBackend.PROMETHEUS:
            try:
                from opentelemetry.exporter.prometheus import PrometheusMetricReader
                readers.append(PrometheusMetricReader())
            except ImportError:
                print("[Telemetry] Prometheus exporter not available", file=sys.stderr)
        elif self.config.metrics_backend == TelemetryBackend.OTLP:
            try:
                from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
                from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
                readers.append(PeriodicExportingMetricReader(
                    OTLPMetricExporter(endpoint=self.config.otlp_endpoint),
                    export_interval_millis=self.config.metrics_interval * 1000,
                ))
            except ImportError:
                print("[Telemetry] OTLP metrics exporter not available", file=sys.stderr)
        
        provider = MeterProvider(resource=resource, metric_readers=readers)
        set_meter_provider(provider)
        self._meter_provider = provider
    
    def get_tracer(self, name: str = "ai-cli"):
        """Get a tracer instance."""
        if not OTEL_AVAILABLE or not self._initialized:
            return NoOpTracer()
        return trace.get_tracer(name, self.config.service_version)
    
    def get_meter(self, name: str = "ai-cli"):
        """Get a meter instance."""
        if not OTEL_AVAILABLE or not self._initialized:
            return NoOpMeter()
        
        if name not in self._meters:
            self._meters[name] = metrics.get_meter(name, self.config.service_version)
        return self._meters[name]
    
    def create_counter(self, name: str, description: str = "", unit: str = "1") -> Any:
        """Create a counter metric."""
        meter = self.get_meter()
        if hasattr(meter, 'create_counter'):
            counter = meter.create_counter(name, description=description, unit=unit)
            self._counters[name] = counter
            return counter
        return NoOpCounter()
    
    def create_histogram(self, name: str, description: str = "", unit: str = "ms") -> Any:
        """Create a histogram metric."""
        meter = self.get_meter()
        if hasattr(meter, 'create_histogram'):
            histogram = meter.create_histogram(name, description=description, unit=unit)
            self._histograms[name] = histogram
            return histogram
        return NoOpHistogram()
    
    def create_gauge(self, name: str, description: str = "", unit: str = "1") -> Any:
        """Create a gauge metric."""
        meter = self.get_meter()
        if hasattr(meter, 'create_gauge'):
            gauge = meter.create_gauge(name, description=description, unit=unit)
            self._gauges[name] = gauge
            return gauge
        return NoOpGauge()
    
    def shutdown(self) -> None:
        """Shutdown telemetry."""
        with self._lock:
            if self._tracer_provider:
                self._tracer_provider.shutdown()
            if self._meter_provider:
                self._meter_provider.shutdown()
            self._initialized = False


# No-op implementations for when OTEL is not available
class NoOpTracer:
    def start_span(self, name: str, **kwargs):
        return NoOpSpan()
    
    def start_as_current_span(self, name: str, **kwargs):
        return NoOpSpanContextManager()


class NoOpSpan:
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass
    def set_attribute(self, key: str, value: Any):
        pass
    def set_attributes(self, attrs: dict):
        pass
    def add_event(self, name: str, attrs: dict = None):
        pass
    def record_exception(self, exc: Exception):
        pass
    def end(self):
        pass
    @property
    def span_context(self):
        return None


class NoOpSpanContextManager:
    def __enter__(self):
        return NoOpSpan()
    def __exit__(self, *args):
        pass


class NoOpMeter:
    def create_counter(self, *args, **kwargs):
        return NoOpCounter()
    def create_histogram(self, *args, **kwargs):
        return NoOpHistogram()
    def create_gauge(self, *args, **kwargs):
        return NoOpGauge()


class NoOpCounter:
    def add(self, value: int, attrs: dict = None):
        pass


class NoOpHistogram:
    def record(self, value: float, attrs: dict = None):
        pass


class NoOpGauge:
    def set(self, value: float, attrs: dict = None):
        pass


# Global telemetry manager
_telemetry_manager: TelemetryManager | None = None


def init_telemetry(config: TelemetryConfig = DEFAULT_CONFIG) -> TelemetryManager:
    """Initialize global telemetry."""
    global _telemetry_manager
    _telemetry_manager = TelemetryManager(config)
    _telemetry_manager.initialize()
    atexit.register(_telemetry_manager.shutdown)
    return _telemetry_manager


def get_telemetry() -> TelemetryManager:
    """Get global telemetry manager."""
    global _telemetry_manager
    if _telemetry_manager is None:
        _telemetry_manager = TelemetryManager()
        _telemetry_manager.initialize()
    return _telemetry_manager


# Convenience functions
def get_tracer(name: str = "ai-cli"):
    return get_telemetry().get_tracer(name)


def get_meter(name: str = "ai-cli"):
    return get_telemetry().get_meter(name)


def create_counter(name: str, description: str = "", unit: str = "1"):
    return get_telemetry().create_counter(name, description, unit)


def create_histogram(name: str, description: str = "", unit: str = "ms"):
    return get_telemetry().create_histogram(name, description, unit)


def create_gauge(name: str, description: str = "", unit: str = "1"):
    return get_telemetry().create_gauge(name, description, unit)


# Pre-defined instruments for ai-cli
def setup_ai_cli_instruments() -> dict[str, Any]:
    """Set up standard ai-cli instruments."""
    telemetry = get_telemetry()
    
    instruments = {
        # Counters
        "commands_total": telemetry.create_counter(
            "ai_cli.commands.total",
            "Total number of commands executed",
            "1",
        ),
        "commands_failed": telemetry.create_counter(
            "ai_cli.commands.failed",
            "Total number of failed commands",
            "1",
        ),
        "autopilot_runs_total": telemetry.create_counter(
            "ai_cli.autopilot.runs.total",
            "Total number of autopilot runs",
            "1",
        ),
        "autopilot_steps_total": telemetry.create_counter(
            "ai_cli.autopilot.steps.total",
            "Total number of autopilot steps",
            "1",
        ),
        "plugin_invocations_total": telemetry.create_counter(
            "ai_cli.plugin.invocations.total",
            "Total number of plugin invocations",
            "1",
        ),
        "security_blocks_total": telemetry.create_counter(
            "ai_cli.security.blocks.total",
            "Total number of security blocks",
            "1",
        ),
        "sandbox_executions_total": telemetry.create_counter(
            "ai_cli.sandbox.executions.total",
            "Total number of sandboxed executions",
            "1",
        ),
        
        # Histograms
        "command_duration": telemetry.create_histogram(
            "ai_cli.command.duration",
            "Command execution duration",
            "ms",
        ),
        "autopilot_run_duration": telemetry.create_histogram(
            "ai_cli.autopilot.run.duration",
            "Autopilot run duration",
            "ms",
        ),
        "autopilot_step_duration": telemetry.create_histogram(
            "ai_cli.autopilot.step.duration",
            "Autopilot step duration",
            "ms",
        ),
        "llm_call_duration": telemetry.create_histogram(
            "ai_cli.llm.call.duration",
            "LLM call duration",
            "ms",
        ),
        "sandbox_overhead": telemetry.create_histogram(
            "ai_cli.sandbox.overhead",
            "Sandbox execution overhead",
            "ms",
        ),
        
        # Gauges
        "active_workers": telemetry.create_gauge(
            "ai_cli.workers.active",
            "Number of active distributed workers",
            "1",
        ),
        "queue_depth": telemetry.create_gauge(
            "ai_cli.queue.depth",
            "Task queue depth",
            "1",
        ),
        "memory_usage": telemetry.create_gauge(
            "ai_cli.memory.usage",
            "Memory usage in bytes",
            "bytes",
        ),
    }
    
    return instruments


# Context managers for common operations
@contextmanager
def trace_command(command: str, command_type: str = "shell") -> Iterator[Any]:
    """Context manager for tracing command execution."""
    tracer = get_tracer()
    with tracer.start_as_current_span(
        f"command.{command_type}",
        attributes={
            "command": command[:100],
            "command.type": command_type,
        },
    ) as span:
        start = time.time()
        try:
            yield span
            span.set_attribute("command.success", True)
        except Exception as e:
            span.set_attribute("command.success", False)
            span.set_attribute("command.error", str(e))
            span.record_exception(e)
            raise
        finally:
            duration_ms = (time.time() - start) * 1000
            span.set_attribute("command.duration_ms", duration_ms)


@contextmanager
def trace_autopilot_run(goal: str) -> Iterator[Any]:
    """Context manager for tracing autopilot run."""
    tracer = get_tracer()
    with tracer.start_as_current_span(
        "autopilot.run",
        attributes={
            "goal": goal[:200],
        },
    ) as span:
        start = time.time()
        try:
            yield span
            span.set_attribute("autopilot.success", True)
        except Exception as e:
            span.set_attribute("autopilot.success", False)
            span.set_attribute("autopilot.error", str(e))
            span.record_exception(e)
            raise
        finally:
            duration_ms = (time.time() - start) * 1000
            span.set_attribute("autopilot.duration_ms", duration_ms)


@contextmanager
def trace_autopilot_step(step_num: int, command: str) -> Iterator[Any]:
    """Context manager for tracing autopilot step."""
    tracer = get_tracer()
    with tracer.start_as_current_span(
        "autopilot.step",
        attributes={
            "step.number": step_num,
            "step.command": command[:100],
        },
    ) as span:
        start = time.time()
        try:
            yield span
            span.set_attribute("step.success", True)
        except Exception as e:
            span.set_attribute("step.success", False)
            span.set_attribute("step.error", str(e))
            span.record_exception(e)
            raise
        finally:
            duration_ms = (time.time() - start) * 1000
            span.set_attribute("step.duration_ms", duration_ms)


@contextmanager
def trace_sandbox_execution(backend: str, command: str) -> Iterator[Any]:
    """Context manager for tracing sandboxed execution."""
    tracer = get_tracer()
    with tracer.start_as_current_span(
        "sandbox.execute",
        attributes={
            "sandbox.backend": backend,
            "sandbox.command": command[:100],
        },
    ) as span:
        start = time.time()
        try:
            yield span
            span.set_attribute("sandbox.success", True)
        except Exception as e:
            span.set_attribute("sandbox.success", False)
            span.set_attribute("sandbox.error", str(e))
            span.record_exception(e)
            raise
        finally:
            duration_ms = (time.time() - start) * 1000
            span.set_attribute("sandbox.duration_ms", duration_ms)
            span.set_attribute("sandbox.overhead_ms", duration_ms)  # Would need baseline


# Structured logging with trace context
class TelemetryLogger:
    """Logger that adds trace context to log records."""
    
    def __init__(self, name: str = "ai-cli"):
        self.logger = __import__("logging").getLogger(name)
        self.tracer = get_tracer()
    
    def _get_trace_context(self) -> dict:
        """Get current trace context."""
        span = trace.get_current_span()
        if span and span.get_span_context().is_valid:
            ctx = span.get_span_context()
            return {
                "trace_id": format(ctx.trace_id, "032x"),
                "span_id": format(ctx.span_id, "016x"),
                "trace_flags": ctx.trace_flags,
            }
        return {}
    
    def _log(self, level: int, msg: str, **kwargs):
        extra = self._get_trace_context()
        extra.update(kwargs)
        self.logger.log(level, msg, extra=extra)
    
    def debug(self, msg: str, **kwargs):
        self._log(10, msg, **kwargs)
    
    def info(self, msg: str, **kwargs):
        self._log(20, msg, **kwargs)
    
    def warning(self, msg: str, **kwargs):
        self._log(30, msg, **kwargs)
    
    def error(self, msg: str, **kwargs):
        self._log(40, msg, **kwargs)
    
    def critical(self, msg: str, **kwargs):
        self._log(50, msg, **kwargs)


def get_logger(name: str = "ai-cli") -> TelemetryLogger:
    """Get a telemetry-aware logger."""
    return TelemetryLogger(name)


# Auto-instrumentation helpers
def instrument_autopilot() -> None:
    """Auto-instrument autopilot module."""
    try:
        import autopilot as ap
        
        original_run_autopilot = ap.run_autopilot
        
        @functools.wraps(original_run_autopilot)
        def traced_run_autopilot(goal, generate, *args, **kwargs):
            with trace_autopilot_run(goal) as span:
                result = original_run_autopilot(goal, generate, *args, **kwargs)
                span.set_attribute("autopilot.done", result.done)
                span.set_attribute("autopilot.steps", len(result.steps))
                return result
        
        ap.run_autopilot = traced_run_autopilot
    except ImportError:
        pass


def instrument_run_command() -> None:
    """Auto-instrument run_command function."""
    try:
        from autopilot import run_command as original_run_command
        
        @functools.wraps(original_run_command)
        def traced_run_command(command, *args, sandbox=False, **kwargs):
            with trace_command(command, "sandbox" if sandbox else "shell") as span:
                span.set_attribute("sandbox.enabled", sandbox)
                result = original_run_command(command, *args, sandbox=sandbox, **kwargs)
                span.set_attribute("command.exit_code", result[1])
                return result
        
        import autopilot as ap
        ap.run_command = traced_run_command
    except ImportError:
        pass


import functools


def auto_instrument() -> None:
    """Auto-instrument all supported modules."""
    instrument_autopilot()
    instrument_run_command()


if __name__ == "__main__":
    if not OTEL_AVAILABLE:
        print("OpenTelemetry not available. Install: pip install opentelemetry-api opentelemetry-sdk", file=sys.stderr)
        sys.exit(1)
    
    if len(sys.argv) < 2:
        print("Usage: telemetry.py <command> [args...]")
        print("Commands:")
        print("  init [service_name]      Initialize telemetry")
        print("  instruments              Set up ai-cli instruments")
        print("  trace <name>             Create a test trace")
        sys.exit(1)
    
    cmd = sys.argv[1]
    
    if cmd == "init":
        service = sys.argv[2] if len(sys.argv) > 2 else "ai-cli"
        config = TelemetryConfig(service_name=service)
        init_telemetry(config)
        print(f"Telemetry initialized for {service}")
    
    elif cmd == "instruments":
        init_telemetry()
        instruments = setup_ai_cli_instruments()
        print(f"Created {len(instruments)} instruments")
    
    elif cmd == "trace":
        name = sys.argv[2] if len(sys.argv) > 2 else "test"
        init_telemetry()
        tracer = get_tracer()
        with tracer.start_as_current_span(name) as span:
            span.set_attribute("test", True)
            print(f"Created trace: {name}")
            time.sleep(0.1)
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)