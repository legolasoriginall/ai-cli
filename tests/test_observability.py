"""Tests for distributed_ai.observability (metrics, logging, tracing, health)."""

import asyncio
import logging
import time
from collections.abc import Coroutine
from typing import Any, TypeVar

import pytest

from distributed_ai import observability as obs
from distributed_ai.observability import (
    HealthCheck,
    HealthChecker,
    LogLevel,
    MetricType,
    MetricsCollector,
    ObservabilityManager,
    StructuredLogger,
    TraceSpan,
    Tracer,
    get_observability,
    init_observability,
    instrument_async,
    instrument_sync,
)


_T = TypeVar("_T")


def _run(coro: Coroutine[Any, Any, _T]) -> _T:
    return asyncio.run(coro)


class TestMetricsCollector:
    def test_counter_increments_and_labels(self) -> None:
        collector = MetricsCollector("svc")
        collector.counter("requests_total", 2, {"method": "GET"})
        collector.counter("requests_total", 3, {"method": "GET"})
        collector.counter("requests_total", 1, {"method": "POST"})
        # Internal keys use unquoted label values; Prometheus output quotes them.
        assert collector.counters["requests_total{method=GET}"] == 5
        assert collector.counters["requests_total{method=POST}"] == 1

    def test_gauge_sets_value(self) -> None:
        collector = MetricsCollector("svc")
        collector.gauge("temperature", 42.5)
        assert collector.gauges["temperature"] == 42.5

    def test_histogram_and_summary_keep_values(self) -> None:
        collector = MetricsCollector("svc")
        collector.histogram("latency", 0.1)
        collector.histogram("latency", 0.2)
        collector.summary("size", 10)
        assert collector.histograms["latency"] == [0.1, 0.2]
        assert collector.summaries["size"] == [10]

    def test_prometheus_format_includes_types_and_buckets(self) -> None:
        collector = MetricsCollector("svc")
        collector.counter("jobs_total", 1)
        collector.gauge("queue_depth", 7)
        collector.histogram("job_seconds", 0.3)
        collector.summary("payload_bytes", 128)
        text = collector.get_prometheus_format()
        assert "# TYPE jobs_total counter" in text
        assert "jobs_total{} 1" in text or "jobs_total 1" in text
        assert "# TYPE queue_depth gauge" in text
        assert "# TYPE job_seconds histogram" in text
        assert "job_seconds_count{} 1" in text
        assert "job_seconds_sum{} 0.3" in text
        assert 'job_seconds_bucket{le="0.5"} 1' in text
        assert 'job_seconds_bucket{le="+Inf"} 1' in text
        assert "# TYPE payload_bytes summary" in text
        assert "payload_bytes_count{} 1" in text

    def test_default_metrics_present(self) -> None:
        collector = MetricsCollector("svc")
        assert "process_uptime_seconds" in collector.gauges
        assert "process_start_time_seconds" in collector.gauges

    def test_get_metrics_payload_shape(self) -> None:
        collector = MetricsCollector("svc")
        payload = collector.get_metrics()
        assert payload["content_type"] == "text/plain; version=0.0.4"
        assert "process_uptime_seconds" in payload["metrics"]


class TestStructuredLogger:
    def test_bind_merges_context(self) -> None:
        base = StructuredLogger("test-bind", LogLevel.INFO)
        bound = base.bind(request_id="r-1")
        assert bound.context == {"request_id": "r-1"}
        assert base.context == {}

    def test_log_levels_do_not_raise(self, caplog: pytest.LogCaptureFixture) -> None:
        logger = StructuredLogger("test-levels", LogLevel.DEBUG)
        with caplog.at_level(logging.DEBUG):
            logger.debug("dbg")
            logger.info("inf")
            logger.warning("warn")
            logger.error("err")
            logger.critical("crit")
        messages = [record.getMessage() for record in caplog.records]
        assert "dbg" in messages
        assert "crit" in messages


class TestTracer:
    def test_trace_span_lifecycle(self) -> None:
        tracer = Tracer("svc")

        async def run() -> TraceSpan:
            async with tracer.trace("op", tags={"k": "v"}) as span:
                return span

        span = _run(run())
        assert span.operation_name == "op"
        assert span.status == "ok"
        assert span.end_time is not None
        assert span.duration_ms() >= 0
        assert tracer.get_span(span.span_id) is span
        assert tracer.get_trace(span.trace_id) == [span]
        assert tracer.get_span("missing") is None
        exported = tracer.export_traces()
        assert exported[0]["operation_name"] == "op"
        assert exported[0]["tags"] == {"k": "v"}

    def test_trace_error_marks_span(self) -> None:
        tracer = Tracer("svc")

        async def run() -> None:
            async with tracer.trace("boom"):
                raise RuntimeError("kaboom")

        with pytest.raises(RuntimeError, match="kaboom"):
            _run(run())
        exported = tracer.export_traces()
        assert exported[0]["status"] == "error"
        assert exported[0]["tags"]["error"] == "kaboom"


class TestHealthChecker:
    def test_overall_status_unknown_then_healthy(self) -> None:
        checker = HealthChecker("svc")
        assert checker.get_overall_status() == "unknown"
        checker.register_check("ok", lambda: HealthCheck(name="ok", status="healthy"))
        _run(checker.run_checks())
        assert checker.get_overall_status() == "healthy"

    def test_unhealthy_and_degraded_precedence(self) -> None:
        checker = HealthChecker("svc")
        checker.register_check("a", lambda: HealthCheck(name="a", status="degraded"))
        checker.register_check("b", lambda: HealthCheck(name="b", status="healthy"))
        _run(checker.run_checks())
        assert checker.get_overall_status() == "degraded"

        checker.register_check("c", lambda: HealthCheck(name="c", status="unhealthy"))
        _run(checker.run_checks())
        assert checker.get_overall_status() == "unhealthy"

    def test_check_exception_becomes_unhealthy(self) -> None:
        checker = HealthChecker("svc")

        def boom() -> HealthCheck:
            raise RuntimeError("down")

        checker.register_check("db", boom)
        results = _run(checker.run_checks())
        assert results["db"].status == "unhealthy"
        assert "down" in results["db"].message

    def test_non_healthcheck_result_is_wrapped(self) -> None:
        checker = HealthChecker("svc")
        checker.register_check("truthy", lambda: True)  # type: ignore[arg-type,return-value]
        results = _run(checker.run_checks())
        assert results["truthy"].status == "healthy"

    def test_async_check_supported(self) -> None:
        checker = HealthChecker("svc")

        async def acheck() -> HealthCheck:
            return HealthCheck(name="async", status="healthy")

        checker.register_check("async", acheck)  # type: ignore[arg-type]
        results = _run(checker.run_checks())
        assert results["async"].status == "healthy"


class TestObservabilityManager:
    def test_default_health_checks(self) -> None:
        manager = ObservabilityManager("svc")
        payload = _run(manager.health_check_endpoint())
        assert payload["status"] == "healthy"
        assert payload["service"] == "svc"
        assert set(payload["checks"]) == {"liveness", "readiness"}

    def test_record_metric_dispatch(self) -> None:
        manager = ObservabilityManager("svc")
        manager.record_metric("hits", 1, MetricType.COUNTER)
        manager.record_metric("depth", 3, MetricType.GAUGE)
        manager.record_metric("lat", 0.5, MetricType.HISTOGRAM)
        manager.record_metric("sz", 10, MetricType.SUMMARY)
        assert manager.metrics.counters["hits"] == 1
        assert manager.metrics.gauges["depth"] == 3
        assert manager.metrics.histograms["lat"] == [0.5]
        assert manager.metrics.summaries["sz"] == [10]

    def test_metrics_endpoint_and_accessors(self) -> None:
        manager = ObservabilityManager("svc")
        assert manager.get_metrics() is manager.metrics
        assert manager.get_tracer() is manager.tracer
        assert manager.get_health() is manager.health
        bound = manager.get_logger(component="core")
        assert bound.context == {"component": "core"}
        assert "process_uptime_seconds" in manager.metrics_endpoint()

    def test_manager_trace_context_manager(self) -> None:
        manager = ObservabilityManager("svc")

        async def run() -> None:
            async with manager.trace("outer", region="eu"):
                pass

        _run(run())
        exported = manager.tracer.export_traces()
        assert exported[0]["operation_name"] == "outer"
        assert exported[0]["tags"] == {"region": "eu"}


class TestInstrumentation:
    def test_instrument_sync_success_and_error(self) -> None:
        manager = ObservabilityManager("svc")

        @instrument_sync(manager)
        def add(a: int, b: int) -> int:
            return a + b

        @instrument_sync(manager)
        def fail() -> None:
            raise ValueError("nope")

        assert add(2, 3) == 5
        with pytest.raises(ValueError):
            fail()
        counters = manager.metrics.counters
        assert counters["add.total{function=add,status=success}"] == 1
        assert counters["fail.total{function=fail,status=error}"] == 1
        assert manager.metrics.histograms["add.duration_ms{function=add}"]

    def test_instrument_async_success_and_error(self) -> None:
        manager = ObservabilityManager("svc")

        @instrument_async(manager, operation_name="custom-op")
        async def fetch() -> str:
            return "done"

        @instrument_async(manager)
        async def explode() -> None:
            raise RuntimeError("bad")

        assert _run(fetch()) == "done"
        with pytest.raises(RuntimeError):
            _run(explode())
        exported = manager.tracer.export_traces()
        names = {entry["operation_name"] for entry in exported}
        assert "custom-op" in names
        counters = manager.metrics.counters
        assert counters["fetch.total{function=fetch,status=success}"] == 1
        assert counters["explode.total{function=explode,status=error}"] == 1


class TestGlobalSingleton:
    def test_init_and_get(self) -> None:
        created = init_observability("global-test")
        assert get_observability() is created
        assert get_observability("other-name") is created
        assert created.service_name == "global-test"

    def test_convenience_functions(self) -> None:
        init_observability("conv-test")
        obs.record_metric("conv_counter", 1, MetricType.COUNTER)
        assert obs.get_metrics().counters["conv_counter"] == 1
        assert obs.get_tracer() is get_observability().get_tracer()
        assert obs.get_logger(x="y").context == {"x": "y"}


def test_trace_span_duration_without_end_time() -> None:
    span = TraceSpan(trace_id="t", span_id="s", parent_span_id=None,
                     operation_name="op", start_time=time.time() - 0.05)
    assert span.duration_ms() >= 50
