from __future__ import annotations

from enum import IntEnum
from typing import Any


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


class ToolError(Exception):
    """Base exception for all agentic tool errors with an explicit ExitCode."""

    def __init__(
        self,
        exit_code: ExitCode | int = ExitCode.GENERAL_ERROR,
        message: str = "",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.exit_code = ExitCode(exit_code) if isinstance(exit_code, int) else exit_code
        self.message = message
        self.details = details or {}

    def __str__(self) -> str:
        return self.message


# Backwards compatibility alias
CtlError = ToolError


class ValidationError(ToolError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(ExitCode.VALIDATION_ERROR, message, details)


class ConfigurationError(ToolError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(ExitCode.CONFIGURATION_ERROR, message, details)


class AuthenticationError(ToolError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(ExitCode.AUTHENTICATION_ERROR, message, details)


class PermissionError(ToolError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(ExitCode.PERMISSION_ERROR, message, details)


class NotFoundError(ToolError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(ExitCode.NOT_FOUND, message, details)


class NetworkError(ToolError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(ExitCode.NETWORK_ERROR, message, details)


class TimeoutError(ToolError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(ExitCode.TIMEOUT, message, details)

