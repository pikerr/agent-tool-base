"""Backward compatibility layer forwarding all exports from agent_tool_base."""
from __future__ import annotations

import warnings

warnings.warn(
    "agent_cli_base is deprecated and will be removed in a future release. "
    "Please import from agent_tool_base instead.",
    DeprecationWarning,
    stacklevel=2,
)

from agent_tool_base import *  # noqa: F401, F403
from agent_tool_base import __all__ as _base_all

__all__ = _base_all
