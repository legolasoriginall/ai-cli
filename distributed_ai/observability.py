"""
Monitoring and Observability for Distributed AI Network

Provides metrics collection, structured logging, distributed tracing,
and health monitoring for the distributed AI network.
"""

import asyncio
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from enum import Enum
from functools import wraps
from typing import Any, AsyncGenerator, Callable, cast
from collections import defaultdict
import threading

logger = logging.getLogger(__name__)


class LogLevel(Enum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class MetricType(Enum):
    COUNTER = "counter"
    GAUGE = "gauge"
    HISTOGRAM = "histogram"
    SUMMARY = "summary"


@dataclass
class Metric:
    """Metric data point"""
    name: str
    value: float
    metric_type: MetricType
    labels: dict[str, str] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    help_text: str = ""


@dataclass
class TraceSpan:
    """Distributed trace span"""
    trace_id: str
    span_id: str
    parent_span_id: str | None
    operation_name: str
    start_time: float
    end_time: float | None = None
    tags: dict[str, str] = field(default_factory=dict)
    logs: list[dict[str, Any]] = field(default_factory=list)
    status: str = "ok"  # ok, error

    def duration_ms(self) -> float:
        if self.end_time:
            return (self.end_time - self.start_time) * 1000
        return (time.time() - self.start_time) * 1000


@dataclass
class HealthCheck:
    """Health check result"""
    name: str
    status: str  # healthy, degraded, unhealthy
    message: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    latency_ms: float = 0.0


class MetricsCollector:
    """
    Collects and exports metrics in Prometheus format.
    """
    
    def __init__(self, service_name: str = "distributed-ai"):
        self.service_name = service_name
        self.metrics: dict[str, list[Metric]] = defaultdict(list)
        self.counters: dict[str, float] = defaultdict(float)
        self.gauges: dict[str, float] = {}
        self.histograms: dict[str, list[float]] = defaultdict(list)
        self.summaries: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()
        self._start_time = time.time()
        
        # Default metrics
        self._init_default_metrics()

    def _init_default_metrics(self) -> None:
        """Initialize default system metrics"""
        self.gauge("process_uptime_seconds", time.time() - self._start_time)
        self.gauge("process_start_time_seconds", self._start_time)

    def counter(self, name: str, value: float = 1, labels: dict[str, str] | None = None, help_text: str = "") -> None:
        """Increment a counter"""
        with self._lock:
            key = self._make_key(name, labels)
            self.counters[key] += value
            metric = Metric(name, self.counters[key], MetricType.COUNTER, labels or {}, help_text=help_text)
            self.metrics[name].append(metric)

    def gauge(self, name: str, value: float, labels: dict[str, str] | None = None, help_text: str = "") -> None:
        """Set a gauge value"""
        with self._lock:
            key = self._make_key(name, labels)
            self.gauges[key] = value
            metric = Metric(name, value, MetricType.GAUGE, labels or {}, help_text=help_text)
            self.metrics[name].append(metric)

    def histogram(self, name: str, value: float, labels: dict[str, str] | None = None, help_text: str = "") -> None:
        """Record a histogram value"""
        with self._lock:
            key = self._make_key(name, labels)
            self.histograms[key].append(value)
            # Keep only last 1000 values
            if len(self.histograms[key]) > 1000:
                self.histograms[key] = self.histograms[key][-1000:]
            metric = Metric(name, value, MetricType.HISTOGRAM, labels or {}, help_text=help_text)
            self.metrics[name].append(metric)

    def summary(self, name: str, value: float, labels: dict[str, str] | None = None, help_text: str = "") -> None:
        """Record a summary value"""
        with self._lock:
            key = self._make_key(name, labels)
            self.summaries[key].append(value)
            if len(self.summaries[key]) > 1000:
                self.summaries[key] = self.summaries[key][-1000:]
            metric = Metric(name, value, MetricType.SUMMARY, labels or {}, help_text=help_text)
            self.metrics[name].append(metric)

    def _make_key(self, name: str, labels: dict[str, str] | None = None) -> str:
        if not labels:
            return name
        label_str = ",".join(f"{k}={v}" for k, v in sorted(labels.items()))
        return f"{name}{{{label_str}}}"

    def get_metrics(self) -> dict[str, Any]:
        """Get all metrics in Prometheus format"""
        with self._lock:
            lines = []
            
            # Counters
            for key, value in self.counters.items():
                name, labels = self._parse_key(key)
                labels_str = self._format_labels(self._parse_labels(key))
                lines.append(f"# TYPE {name} counter")
                lines.append(f"{name}{labels_str} {value}")
            
            # Gauges
            for key, value in self.gauges.items():
                name, labels = self._parse_key(key)
                labels_str = self._format_labels(self._parse_labels(key))
                lines.append(f"# TYPE {name} gauge")
                lines.append(f"{name}{labels_str} {value}")
            
            # Histograms
            for key, values in self.histograms.items():
                if not values:
                    continue
                name, labels = self._parse_key(key)
                labels_str = self._format_labels(self._parse_labels(key))
                count = len(values)
                sum_val = sum(values)
                lines.append(f"# TYPE {name} histogram")
                lines.append(f"{name}_count{labels_str} {count}")
                lines.append(f"{name}_sum{labels_str} {sum_val}")
                # Buckets (simplified)
                for le in [0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]:
                    count_le = sum(1 for v in values if v <= le)
                    le_labels = f'{labels_str[:-1]},le="{le}"}}' if labels_str != "{}" else f'{{le="{le}"}}'
                    lines.append(f"{name}_bucket{le_labels} {count_le}")
                lines.append(f'{name}_bucket{labels_str[:-1]},le="+Inf"}} {count}')
            
            # Summaries
            for key, values in self.summaries.items():
                if not values:
                    continue
                name, labels = self._parse_key(key)
                labels_str = self._format_labels(self._parse_labels(key))
                count = len(values)
                sum_val = sum(values)
                lines.append(f"# TYPE {name} summary")
                lines.append(f"{name}_count{labels_str} {count}")
                lines.append(f"{name}_sum{labels_str} {sum_val}")
            
            return {"metrics": "\n".join(lines), "content_type": "text/plain; version=0.0.4"}

    def _parse_key(self, key: str) -> tuple[str, dict[str, str]]:
        if "{" not in key:
            return key, {}
        name, labels_part = key.split("{", 1)
        labels_part = labels_part.rstrip("}")
        labels = {}
        for pair in labels_part.split(","):
            if "=" in pair:
                k, v = pair.split("=", 1)
                labels[k] = v.strip('"')
        return name, labels

    def _parse_labels(self, key: str) -> dict[str, str]:
        _, labels = self._parse_key(key)
        return labels

    def _format_labels(self, labels: dict[str, str]) -> str:
        if not labels:
            return "{}"
        return "{" + ",".join(f'{k}="{v}"' for k, v in sorted(labels.items())) + "}"

    def get_prometheus_format(self) -> str:
        """Get metrics in Prometheus text format"""
        result = self.get_metrics()
        return str(result["metrics"])


class StructuredLogger:
    """
    Structured JSON logger with context support.
    """
    
    def __init__(self, name: str, level: LogLevel = LogLevel.INFO):
        self.logger = logging.getLogger(name)
        self.logger.setLevel(getattr(logging, level.value.upper()))
        self.context: dict[str, Any] = {}
        self._setup_handler()
    
    def _setup_handler(self) -> None:
        """Setup JSON formatter"""
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            '{"timestamp": "%(asctime)s", "level": "%(levelname)s", '
            '"logger": "%(name)s", "message": "%(message)s", '
            '"context": %(context)s}'
        )
        handler.setFormatter(formatter)
        self.logger.handlers = [handler]
    
    def bind(self, **context: Any) -> "StructuredLogger":
        """Create new logger with additional context"""
        new_logger = StructuredLogger(self.logger.name)
        new_logger.logger = self.logger
        new_logger.context = {**self.context, **context}
        return new_logger
    
    def _log(self, level: LogLevel, message: str, **kwargs: Any) -> None:
        context = {**self.context, **kwargs}
        extra = {"context": json.dumps(context, default=str)}
        getattr(self.logger, level.value)(message, extra=extra)
    
    def debug(self, message: str, **kwargs: Any) -> None:
        self._log(LogLevel.DEBUG, message, **kwargs)
    
    def info(self, message: str, **kwargs: Any) -> None:
        self._log(LogLevel.INFO, message, **kwargs)
    
    def warning(self, message: str, **kwargs: Any) -> None:
        self._log(LogLevel.WARNING, message, **kwargs)
    
    def error(self, message: str, **kwargs: Any) -> None:
        self._log(LogLevel.ERROR, message, **kwargs)
    
    def critical(self, message: str, **kwargs: Any) -> None:
        self._log(LogLevel.CRITICAL, message, **kwargs)


class Tracer:
    """
    Distributed tracer for request tracing.
    """
    
    def __init__(self, service_name: str):
        self.service_name = service_name
        self.spans: dict[str, TraceSpan] = {}
        self._lock = threading.Lock()
    
    @asynccontextmanager
    async def trace(self, operation_name: str, parent_span_id: str | None = None, 
                    tags: dict[str, str] | None = None) -> AsyncGenerator[TraceSpan, None]:
        """Create a new trace span"""
        trace_id = str(uuid.uuid4())[:16]
        span_id = str(uuid.uuid4())[:16]
        
        span = TraceSpan(
            trace_id=trace_id,
            span_id=span_id,
            parent_span_id=parent_span_id,
            operation_name=operation_name,
            start_time=time.time(),
            tags=tags or {}
        )
        
        with self._lock:
            self.spans[span_id] = span
        
        try:
            yield span
            span.status = "ok"
        except Exception as e:
            span.status = "error"
            span.tags["error"] = str(e)
            raise
        finally:
            span.end_time = time.time()
            with self._lock:
                # Keep only recent spans
                if len(self.spans) > 10000:
                    # Remove oldest spans
                    sorted_spans = sorted(self.spans.items(), key=lambda x: x[1].start_time)
                    for k, _ in sorted_spans[:len(self.spans) - 8000]:
                        del self.spans[k]
    
    def get_span(self, span_id: str) -> TraceSpan | None:
        with self._lock:
            return self.spans.get(span_id)
    
    def get_trace(self, trace_id: str) -> list[TraceSpan]:
        with self._lock:
            return [s for s in self.spans.values() if s.trace_id == trace_id]
    
    def export_traces(self) -> list[dict[str, Any]]:
        """Export traces in JSON format"""
        with self._lock:
            return [
                {
                    "trace_id": s.trace_id,
                    "span_id": s.span_id,
                    "parent_span_id": s.parent_span_id,
                    "operation_name": s.operation_name,
                    "start_time": s.start_time,
                    "end_time": s.end_time,
                    "duration_ms": s.duration_ms(),
                    "tags": s.tags,
                    "logs": s.logs,
                    "status": s.status
                }
                for s in self.spans.values()
            ]


class HealthChecker:
    """
    Health check manager for service health monitoring.
    """
    
    def __init__(self, service_name: str):
        self.service_name = service_name
        self.checks: dict[str, Callable[..., Any]] = {}
        self.results: dict[str, HealthCheck] = {}
        self._lock = threading.Lock()
    
    def register_check(self, name: str, check_fn: Callable[[], HealthCheck]) -> None:
        """Register a health check"""
        with self._lock:
            self.checks[name] = check_fn
    
    async def run_checks(self) -> dict[str, HealthCheck]:
        """Run all registered health checks"""
        results: dict[str, HealthCheck] = {}
        
        for name, check_fn in self.checks.items():
            start = time.time()
            try:
                if asyncio.iscoroutinefunction(check_fn):
                    result = await check_fn()
                else:
                    result = check_fn()
                
                if not isinstance(result, HealthCheck):
                    result = HealthCheck(
                        name=name,
                        status="healthy" if result else "unhealthy",
                        message="Check passed" if result else "Check failed"
                    )
                
                result.latency_ms = (time.time() - start) * 1000
                results[name] = result
                
            except Exception as e:
                results[name] = HealthCheck(
                    name=name,
                    status="unhealthy",
                    message=str(e),
                    latency_ms=(time.time() - start) * 1000
                )
        
        with self._lock:
            self.results = results
        
        return results
    
    def get_overall_status(self) -> str:
        """Get overall service health status"""
        with self._lock:
            if not self.results:
                return "unknown"
            
            statuses = [r.status for r in self.results.values()]
            if "unhealthy" in statuses:
                return "unhealthy"
            elif "degraded" in statuses:
                return "degraded"
            return "healthy"
    
    def get_all_results(self) -> dict[str, HealthCheck]:
        with self._lock:
            return dict(self.results)


class ObservabilityManager:
    """
    Central observability manager combining metrics, logging, tracing, and health checks.
    """
    
    def __init__(self, service_name: str):
        self.service_name = service_name
        self.metrics = MetricsCollector(service_name)
        self.logger = StructuredLogger(service_name)
        self.tracer = Tracer(service_name)
        self.health = HealthChecker(service_name)
        self._setup_default_health_checks()
    
    def _setup_default_health_checks(self) -> None:
        """Setup default health checks"""
        self.health.register_check("liveness", lambda: HealthCheck(
            name="liveness",
            status="healthy",
            message="Service is alive"
        ))
        
        self.health.register_check("readiness", self._readiness_check)
    
    def _readiness_check(self) -> HealthCheck:
        """Check if service is ready to serve traffic"""
        # Override in subclasses to add actual readiness logic
        return HealthCheck(
            name="readiness",
            status="healthy",
            message="Service is ready"
        )
    
    def get_logger(self, **context: Any) -> StructuredLogger:
        """Get logger with context"""
        return self.logger.bind(**context)
    
    def get_tracer(self) -> Tracer:
        return self.tracer
    
    def get_metrics(self) -> MetricsCollector:
        return self.metrics
    
    def get_health(self) -> HealthChecker:
        return self.health
    
    @asynccontextmanager
    async def trace(self, operation_name: str, **tags: Any) -> AsyncGenerator[TraceSpan, None]:
        """Context manager for tracing"""
        async with self.tracer.trace(operation_name, tags=tags) as span:
            yield span
    
    def record_metric(self, name: str, value: float, metric_type: MetricType = MetricType.GAUGE,
                      labels: dict[str, str] | None = None, help_text: str = "") -> None:
        """Record a metric"""
        if metric_type == MetricType.COUNTER:
            self.metrics.counter(name, value, labels, help_text)
        elif metric_type == MetricType.GAUGE:
            self.metrics.gauge(name, value, labels, help_text)
        elif metric_type == MetricType.HISTOGRAM:
            self.metrics.histogram(name, value, labels, help_text)
        elif metric_type == MetricType.SUMMARY:
            self.metrics.summary(name, value, labels, help_text)
    
    async def health_check_endpoint(self) -> dict[str, Any]:
        """Get health check results for HTTP endpoint"""
        results = await self.health.run_checks()
        overall = self.health.get_overall_status()
        
        return {
            "status": overall,
            "service": self.service_name,
            "timestamp": time.time(),
            "checks": {
                name: {
                    "status": r.status,
                    "message": r.message,
                    "latency_ms": r.latency_ms,
                    "details": r.details
                }
                for name, r in results.items()
            }
        }
    
    def metrics_endpoint(self) -> str:
        """Get metrics in Prometheus format"""
        return self.metrics.get_prometheus_format()


def instrument_async(observability: ObservabilityManager, operation_name: str | None = None) -> Callable[..., Any]:
    """Decorator to automatically trace async functions"""
    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            name = operation_name or f"{func.__module__}.{func.__name__}"
            async with observability.trace(name) as span:
                start = time.time()
                try:
                    result = await func(*args, **kwargs)
                    span.tags["success"] = "true"
                    observability.record_metric(
                        f"{func.__name__}.duration_ms",
                        (time.time() - start) * 1000,
                        MetricType.HISTOGRAM,
                        {"function": func.__name__}
                    )
                    observability.record_metric(
                        f"{func.__name__}.total",
                        1,
                        MetricType.COUNTER,
                        {"function": func.__name__, "status": "success"}
                    )
                    return result
                except Exception as e:
                    span.tags["error"] = str(e)
                    observability.record_metric(
                        f"{func.__name__}.total",
                        1,
                        MetricType.COUNTER,
                        {"function": func.__name__, "status": "error"}
                    )
                    raise
        return wrapper
    return decorator


def instrument_sync(observability: ObservabilityManager, operation_name: str | None = None) -> Callable[..., Any]:
    """Decorator to automatically trace sync functions"""
    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            name = operation_name or f"{func.__module__}.{func.__name__}"
            # For sync functions, we can't use async context manager
            # Just record metrics
            start = time.time()
            try:
                result = func(*args, **kwargs)
                observability.record_metric(
                    f"{func.__name__}.duration_ms",
                    (time.time() - start) * 1000,
                    MetricType.HISTOGRAM,
                    {"function": func.__name__}
                )
                observability.record_metric(
                    f"{func.__name__}.total",
                    1,
                    MetricType.COUNTER,
                    {"function": func.__name__, "status": "success"}
                )
                return result
            except Exception as e:
                observability.record_metric(
                    f"{func.__name__}.total",
                    1,
                    MetricType.COUNTER,
                    {"function": func.__name__, "status": "error"}
                )
                raise
        return wrapper
    return decorator


# Global observability instance
_global_observability: ObservabilityManager | None = None


def get_observability(service_name: str = "distributed-ai") -> ObservabilityManager:
    """Get or create global observability instance"""
    global _global_observability
    if _global_observability is None:
        _global_observability = ObservabilityManager(service_name)
    return _global_observability


def init_observability(service_name: str) -> ObservabilityManager:
    """Initialize global observability"""
    global _global_observability
    _global_observability = ObservabilityManager(service_name)
    return _global_observability


# Convenience functions
def get_logger(**context: Any) -> StructuredLogger:
    return get_observability().get_logger(**context)


def get_tracer() -> Tracer:
    return get_observability().get_tracer()


def get_metrics() -> MetricsCollector:
    return get_observability().get_metrics()


def record_metric(name: str, value: float, metric_type: MetricType = MetricType.GAUGE,
                  labels: dict[str, str] | None = None, help_text: str = "") -> None:
    get_observability().record_metric(name, value, metric_type, labels, help_text)


def trace(operation_name: str | None = None, **tags: Any) -> Callable[..., Any]:
    """Decorator for tracing async functions"""
    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        return cast(Callable[..., Any], instrument_async(get_observability(), operation_name)(func))
    return decorator


# Export
__all__ = [
    "LogLevel",
    "MetricType",
    "Metric",
    "TraceSpan",
    "HealthCheck",
    "MetricsCollector",
    "StructuredLogger",
    "Tracer",
    "HealthChecker",
    "ObservabilityManager",
    "instrument_async",
    "instrument_sync",
    "get_observability",
    "init_observability",
    "get_logger",
    "get_tracer",
    "get_metrics",
    "record_metric",
    "trace",
]