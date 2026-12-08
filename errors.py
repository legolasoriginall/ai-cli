"""Structured errors for ai-cli.

Every failure that crosses a boundary (CLI exit, HTTP response, JSON event)
should carry a stable machine-readable ``code`` next to the human message.
Historically each module invented its own strings ("rate limit exceeded",
``f"generation failed: {exc}"`` ...), so clients could only match text.

``AiCliError`` is the one exception type; subclasses pin a default code,
exit code and HTTP status. ``to_dict()`` produces the wire shape::

    {"error": "rate limit exceeded", "code": "rate_limited",
     "hint": "wait and retry", "context": {...}}

The ``error`` key is kept for backwards compatibility with existing clients
(``ai_client`` reads ``.get("error")``).

Exit codes are small ints so shell scripts can branch without parsing text:
1 generic, 2 usage/config, 3 model, 4 generation, 5 provider, 6 auth,
7 rate limit, 8 request, 9 permission, 10 tool, 11 scope, 12 timeout.
"""

from __future__ import annotations

from enum import Enum
from typing import Any


class ErrorCode(str, Enum):
    UNKNOWN = "unknown_error"
    CONFIG_INVALID = "config_invalid"
    CONFIG_NOT_FOUND = "config_not_found"
    CONFIG_PARSE_ERROR = "config_parse_error"
    INVALID_INPUT = "invalid_input"
    BAD_REQUEST = "bad_request"
    REQUEST_TOO_LARGE = "request_too_large"
    NOT_FOUND = "not_found"
    MODEL_NOT_READY = "model_not_ready"
    MODEL_LOAD_FAILED = "model_load_failed"
    GENERATION_FAILED = "generation_failed"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    PROVIDER_BAD_RESPONSE = "provider_bad_response"
    AUTH_FAILED = "auth_failed"
    FORBIDDEN = "forbidden"
    RATE_LIMITED = "rate_limited"
    PERMISSION_DENIED = "permission_denied"
    PATH_NOT_GRANTED = "path_not_granted"
    TOOL_FAILED = "tool_failed"
    SCOPE_ERROR = "scope_error"
    TIMEOUT = "timeout"


class AiCliError(Exception):
    """Base structured error. ``code``/``http_status``/``exit_code`` default
    per subclass but can be overridden per instance."""

    code: ErrorCode = ErrorCode.UNKNOWN
    http_status: int = 500
    exit_code: int = 1

    def __init__(
        self,
        message: str = "",
        *,
        code: ErrorCode | str | None = None,
        hint: str = "",
        context: dict[str, Any] | None = None,
        http_status: int | None = None,
        exit_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message or self.__class__.__name__
        if code is not None:
            self.code = code if isinstance(code, ErrorCode) else ErrorCode(code)
        self.hint = hint
        self.context: dict[str, Any] = dict(context or {})
        if http_status is not None:
            self.http_status = http_status
        if exit_code is not None:
            self.exit_code = exit_code

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"error": self.message, "code": self.code.value}
        if self.hint:
            payload["hint"] = self.hint
        if self.context:
            payload["context"] = self.context
        return payload

    def render(self) -> str:
        head = f"[{self.code.value}] {self.message}"
        return f"{head}\nHint: {self.hint}" if self.hint else head

    def __str__(self) -> str:  # keep logs one-line; render() for humans
        return f"{self.code.value}: {self.message}"


class ConfigError(AiCliError):
    code = ErrorCode.CONFIG_INVALID
    http_status = 400
    exit_code = 2


class ConfigNotFoundError(ConfigError):
    code = ErrorCode.CONFIG_NOT_FOUND
    http_status = 404


class ConfigParseError(ConfigError):
    code = ErrorCode.CONFIG_PARSE_ERROR
    http_status = 400


class InvalidInputError(AiCliError):
    code = ErrorCode.INVALID_INPUT
    http_status = 400
    exit_code = 2


class BadRequestError(AiCliError):
    code = ErrorCode.BAD_REQUEST
    http_status = 400
    exit_code = 8


class RequestTooLargeError(AiCliError):
    code = ErrorCode.REQUEST_TOO_LARGE
    http_status = 413
    exit_code = 8


class NotFoundError(AiCliError):
    code = ErrorCode.NOT_FOUND
    http_status = 404
    exit_code = 8


class ModelNotReadyError(AiCliError):
    code = ErrorCode.MODEL_NOT_READY
    http_status = 503
    exit_code = 3


class ModelLoadError(AiCliError):
    code = ErrorCode.MODEL_LOAD_FAILED
    http_status = 503
    exit_code = 3


class GenerationError(AiCliError):
    code = ErrorCode.GENERATION_FAILED
    http_status = 500
    exit_code = 4


class ProviderError(AiCliError):
    code = ErrorCode.PROVIDER_UNAVAILABLE
    http_status = 503
    exit_code = 5


class ProviderBadResponseError(ProviderError):
    code = ErrorCode.PROVIDER_BAD_RESPONSE
    http_status = 502


class AuthError(AiCliError):
    code = ErrorCode.AUTH_FAILED
    http_status = 401
    exit_code = 6


class ForbiddenError(AiCliError):
    code = ErrorCode.FORBIDDEN
    http_status = 403
    exit_code = 6


class RateLimitError(AiCliError):
    code = ErrorCode.RATE_LIMITED
    http_status = 429
    exit_code = 7


class PermissionDeniedError(AiCliError):
    code = ErrorCode.PERMISSION_DENIED
    http_status = 403
    exit_code = 9


class PathNotGrantedError(PermissionDeniedError):
    code = ErrorCode.PATH_NOT_GRANTED


class ToolError(AiCliError):
    code = ErrorCode.TOOL_FAILED
    http_status = 500
    exit_code = 10


class ScopeRefusedError(AiCliError):
    """Out-of-scope pentest target refused before any packet is sent."""

    code = ErrorCode.SCOPE_ERROR
    http_status = 403
    exit_code = 11


class TimeoutError_(AiCliError):  # trailing underscore avoids shadowing builtin
    code = ErrorCode.TIMEOUT
    http_status = 504
    exit_code = 12


# Friendly alias without shadowing the builtin inside this module.
CliTimeoutError = TimeoutError_


def error_payload(code: ErrorCode | str, message: str, hint: str = "",
                  context: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a wire error dict without raising (for HTTP handlers)."""
    return AiCliError(message, code=code, hint=hint, context=context).to_dict()


def classify(exc: BaseException) -> AiCliError:
    """Map an arbitrary exception onto the structured taxonomy.

    Already-structured errors pass through untouched; well-known builtins map
    to their closest code so old ``except Exception`` sites can re-raise.
    """
    if isinstance(exc, AiCliError):
        return exc
    if isinstance(exc, FileNotFoundError):
        return NotFoundError(str(exc) or "not found")
    if isinstance(exc, PermissionError):
        return PermissionDeniedError(str(exc) or "permission denied")
    if isinstance(exc, TimeoutError):
        return CliTimeoutError(str(exc) or "timed out")
    if isinstance(exc, ValueError):
        return BadRequestError(str(exc) or "invalid value")
    return AiCliError(str(exc) or exc.__class__.__name__)


def exit_code_for(exc: BaseException) -> int:
    return classify(exc).exit_code
