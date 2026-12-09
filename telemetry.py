"""Structured logging for ai-cli — OpenTelemetry compatible, zero dependencies.

Usage:
    from telemetry import get_logger, record_metric
    
    log = get_logger(__name__)
    log.info("starting task", task="build", version="1.0")
    record_metric("ai.code.turns", 3, {"model": "qwen", "provider": "local"})
"""

import json
import os
import sys
import subprocess
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from collections.abc import Iterator
from typing import Any, cast

# Configuration via environment
LOG_LEVEL = os.environ.get("AI_LOG_LEVEL", "INFO").upper()
LOG_FORMAT = os.environ.get("AI_LOG_FORMAT", "json")  # json | text
LOG_FILE = os.environ.get("AI_LOG_FILE", "")  # empty = stderr
OTEL_EXPORTER = os.environ.get("AI_OTEL_EXPORTER", "")  # http | console | none

_LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40}
_MIN_LEVEL = _LEVELS.get(LOG_LEVEL, 20)

_lock = threading.Lock()
_counters: dict[str, int] = {}
_histograms: dict[str, list[float]] = {}


@dataclass(slots=True)
class LogRecord:
    timestamp: str
    level: str
    logger: str
    message: str
    fields: dict[str, Any] = field(default_factory=dict)


class Logger:
    def __init__(self, name: str):
        self.name = name

    def _log(self, level: str, message: str, **fields: Any) -> None:
        if _LEVELS.get(level, 20) < _MIN_LEVEL:
            return
        record = LogRecord(
            timestamp=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            level=level,
            logger=self.name,
            message=message,
            fields=fields,
        )
        self._emit(record)

    def _emit(self, record: LogRecord) -> None:
        out = sys.stderr
        if LOG_FILE:
            try:
                out = open(LOG_FILE, "a", encoding="utf-8")
            except OSError:
                pass
        with _lock:
            if LOG_FORMAT == "json":
                data = {
                    "ts": record.timestamp,
                    "level": record.level,
                    "logger": record.logger,
                    "msg": record.message,
                    **record.fields,
                }
                out.write(json.dumps(data, ensure_ascii=False) + "\n")
            else:
                fields = " ".join(f"{k}={v}" for k, v in record.fields.items())
                out.write(f"{record.timestamp} [{record.level}] {record.logger}: {record.message} {fields}\n")
            if out is not sys.stderr:
                out.close()

    def debug(self, message: str, **fields: Any) -> None:
        self._log("DEBUG", message, **fields)

    def info(self, message: str, **fields: Any) -> None:
        self._log("INFO", message, **fields)

    def warning(self, message: str, **fields: Any) -> None:
        self._log("WARNING", message, **fields)

    def error(self, message: str, **fields: Any) -> None:
        self._log("ERROR", message, **fields)


_loggers: dict[str, Logger] = {}


def get_logger(name: str) -> Logger:
    if name not in _loggers:
        _loggers[name] = Logger(name)
    return _loggers[name]


# Metrics (counters + histograms)
def record_metric(name: str, value: float = 1, attributes: dict[str, str] | None = None) -> None:
    """Record a metric. Counters auto-increment, histograms collect values."""
    key = name
    if attributes:
        key += "{" + ",".join(f"{k}={v}" for k, v in sorted(attributes.items())) + "}"
    with _lock:
        if isinstance(value, int) and value == 1 and name not in _histograms:
            _counters[key] = _counters.get(key, 0) + 1
        else:
            _histograms.setdefault(key, []).append(value)


def get_metrics() -> dict[str, Any]:
    """Return current metrics snapshot."""
    with _lock:
        return {
            "counters": dict(_counters),
            "histograms": {k: {"count": len(v), "sum": sum(v), "min": min(v), "max": max(v)}
                           for k, v in _histograms.items()},
        }


def reset_metrics() -> None:
    with _lock:
        _counters.clear()
        _histograms.clear()


@contextmanager
def timed(name: str, attributes: dict[str, str] | None = None) -> Iterator[None]:
    """Context manager to record duration histogram."""
    start = time.perf_counter()
    try:
        yield
    finally:
        duration_ms = (time.perf_counter() - start) * 1000
        record_metric(name, duration_ms, attributes)


# Convenience: instrumented subprocess
def run_logged(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
    """Run subprocess with structured logging."""
    log = get_logger("subprocess")
    log.debug("running command", cmd=cmd)
    with timed("subprocess.duration_ms", {"cmd": cmd[0]}):
        return cast(subprocess.CompletedProcess[str], subprocess.run(cmd, **kwargs))


