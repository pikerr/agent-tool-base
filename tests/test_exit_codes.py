from __future__ import annotations

import pytest
from agent_tool_base.exit_codes import (
    AuthenticationError,
    ConfigurationError,
    CtlError,
    ExitCode,
    NetworkError,
    NotFoundError,
    PermissionError,
    TimeoutError,
    ValidationError,
)


def test_exit_code_values():
    assert ExitCode.OK == 0
    assert ExitCode.GENERAL_ERROR == 1
    assert ExitCode.VALIDATION_ERROR == 2
    assert ExitCode.CONFIGURATION_ERROR == 3
    assert ExitCode.AUTHENTICATION_ERROR == 4
    assert ExitCode.PERMISSION_ERROR == 5
    assert ExitCode.NOT_FOUND == 6
    assert ExitCode.CONFIRMATION_REQUIRED == 7
    assert ExitCode.RATE_LIMITED == 8
    assert ExitCode.TIMEOUT == 9
    assert ExitCode.NETWORK_ERROR == 10
    assert ExitCode.PROVIDER_ERROR == 11
    assert ExitCode.PROVIDER_UNAVAILABLE == 12
    assert ExitCode.INVALID_RESPONSE == 13
    assert ExitCode.OUTCOME_UNKNOWN == 14
    assert ExitCode.CANCELLED == 130


def test_ctl_error_hierarchy():
    err = ValidationError("Bad input", details={"field": "ip"})
    assert err.exit_code == ExitCode.VALIDATION_ERROR
    assert str(err) == "Bad input"
    assert err.details == {"field": "ip"}

    assert AuthenticationError("Denied").exit_code == ExitCode.AUTHENTICATION_ERROR
    assert ConfigurationError("Bad config").exit_code == ExitCode.CONFIGURATION_ERROR
    assert PermissionError("Forbidden").exit_code == ExitCode.PERMISSION_ERROR
    assert NotFoundError("Missing").exit_code == ExitCode.NOT_FOUND
    assert NetworkError("Unreachable").exit_code == ExitCode.NETWORK_ERROR
    assert TimeoutError("Timed out").exit_code == ExitCode.TIMEOUT


def test_tool_error_alias():
    from agent_tool_base.exit_codes import CtlError, ToolError, ValidationError

    err = ToolError(ExitCode.VALIDATION_ERROR, "Invalid param")
    assert err.exit_code == ExitCode.VALIDATION_ERROR
    assert issubclass(ValidationError, ToolError)
    assert issubclass(ValidationError, CtlError)
    assert CtlError is ToolError

