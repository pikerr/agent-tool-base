from __future__ import annotations

import json
from enum import IntEnum
from typing import Any

from .redaction import redact_data, redact_text


class ExitCode(IntEnum):
    """Standardized POSIX exit codes for agentic tool utilities."""
    OK = 0
    GENERAL_ERROR = 1
    VALIDATION_ERROR = 2
    CONFIGURATION_ERROR = 3
    AUTHENTICATION_ERROR = 4
    PERMISSION_ERROR = 5
    NOT_FOUND = 6
    CONFIRMATION_REQUIRED = 7
    RATE_LIMITED = 8
    TIMEOUT = 9
    NETWORK_ERROR = 10
    PROVIDER_ERROR = 11
    PROVIDER_UNAVAILABLE = 12
    INVALID_RESPONSE = 13
    OUTCOME_UNKNOWN = 14
    CANCELLED = 130


RETRY_SAFE_CODES: frozenset[ExitCode] = frozenset({
    ExitCode.RATE_LIMITED,
    ExitCode.NETWORK_ERROR,
    ExitCode.PROVIDER_UNAVAILABLE,
})


class ToolError(Exception):
    """Base exception for all agentic tool errors with an explicit ExitCode."""

    def __init__(
        self,
        exit_code: ExitCode | int = ExitCode.GENERAL_ERROR,
        message: str = "",
        details: dict[str, Any] | None = None,
        retry_safe: bool | None = None,
    ) -> None:
        super().__init__(message)
        self.exit_code = ExitCode(exit_code) if isinstance(exit_code, int) else exit_code
        self.message = message
        self.details = details or {}
        self.retry_safe = (
            retry_safe if retry_safe is not None else (self.exit_code in RETRY_SAFE_CODES)
        )

    def __str__(self) -> str:
        return self.message

    def to_error_dict(self) -> dict[str, Any]:
        """Return a structured, redacted JSON-serializable error envelope."""
        err_obj: dict[str, Any] = {
            "code": self.exit_code.name.lower(),
            "exit_code": int(self.exit_code),
            "message": redact_text(self.message),
            "retry": {"safe": self.retry_safe},
        }
        if self.details:
            err_obj["details"] = redact_data(self.details)
        return {"error": err_obj}


# Backwards compatibility alias
CtlError = ToolError


class ValidationError(ToolError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(ExitCode.VALIDATION_ERROR, message, details, retry_safe=False)


class ConfigurationError(ToolError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(ExitCode.CONFIGURATION_ERROR, message, details, retry_safe=False)


class AuthenticationError(ToolError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(ExitCode.AUTHENTICATION_ERROR, message, details, retry_safe=False)


class PermissionError(ToolError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(ExitCode.PERMISSION_ERROR, message, details, retry_safe=False)


class NotFoundError(ToolError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(ExitCode.NOT_FOUND, message, details, retry_safe=False)


class ConfirmationRequiredError(ToolError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(ExitCode.CONFIRMATION_REQUIRED, message, details, retry_safe=False)


class NetworkError(ToolError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(ExitCode.NETWORK_ERROR, message, details, retry_safe=True)


class TimeoutError(ToolError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(ExitCode.TIMEOUT, message, details, retry_safe=False)


class OutcomeUnknownError(ToolError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(ExitCode.OUTCOME_UNKNOWN, message, details, retry_safe=False)


def require_confirmation(confirmed: bool, action: str) -> None:
    """Enforce Exit Code 7 (confirmation_required) for mutating operations."""
    if not confirmed:
        raise ConfirmationRequiredError(
            f"Confirmation required to {action}. Re-run with --yes / -y after user approval.",
            details={"action": action},
        )


def render_error(err: BaseException, as_json: bool = False) -> str:
    """Render any exception as a single JSON line (machine mode) or concise text (human mode)."""
    if isinstance(err, ToolError):
        if as_json:
            return json.dumps(err.to_error_dict(), ensure_ascii=False)
        return f"Error ({err.exit_code.name}): {redact_text(err.message)}"

    fallback = ToolError(ExitCode.GENERAL_ERROR, str(err), retry_safe=False)
    if as_json:
        return json.dumps(fallback.to_error_dict(), ensure_ascii=False)
    return f"Unexpected error: {redact_text(str(err))}"

