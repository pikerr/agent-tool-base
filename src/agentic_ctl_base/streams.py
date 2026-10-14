from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from typing import Any

from .redaction import redact_data, redact_text


@dataclass
class Streams:
    """Manages stdout (payload data) and stderr (diagnostics and progress) streams."""

    def data(self, text: str) -> None:
        """Write raw payload text directly to stdout with a newline."""
        sys.stdout.write(f"{text}\n")
        sys.stdout.flush()

    def diagnostic(self, text: str) -> None:
        """Write diagnostic, error, or warning text to stderr after credential scrubbing."""
        safe_text = redact_text(text)
        sys.stderr.write(f"{safe_text}\n")
        sys.stderr.flush()

    def progress(self, text: str) -> None:
        """Write an in-place progress update line to stderr."""
        safe_text = redact_text(text)
        padded = safe_text.ljust(72)
        sys.stderr.write(f"\r{padded}" if safe_text else "\r\033[K")
        sys.stderr.flush()

    def json_output(self, payload: Any, redact: bool = True, indent: int | None = 2) -> None:
        """Serialize data to formatted JSON and output to stdout."""
        clean_data = redact_data(payload) if redact else payload
        formatted = json.dumps(clean_data, ensure_ascii=False, indent=indent)
        self.data(formatted)


@dataclass
class CapturedStreams(Streams):
    """Memory buffer stream implementation for unit testing."""
    stdout: list[str] = field(default_factory=list)
    stderr: list[str] = field(default_factory=list)

    def data(self, text: str) -> None:
        self.stdout.append(text)

    def diagnostic(self, text: str) -> None:
        self.stderr.append(redact_text(text))

    def progress(self, text: str) -> None:
        self.stderr.append(redact_text(text))

    def json_output(self, payload: Any, redact: bool = True, indent: int | None = 2) -> None:
        clean_data = redact_data(payload) if redact else payload
        formatted = json.dumps(clean_data, ensure_ascii=False, indent=indent)
        self.data(formatted)


def is_agent_environment() -> bool:
    """Detect if the current process is running inside an AI coding agent."""
    agent_vars = ("AI_AGENT", "CLAUDECODE", "CLAUDE_CODE", "ANTIGRAVITY", "OPENCLAW")
    return any(os.environ.get(var) in ("1", "true", "True") for var in agent_vars)


def is_piped() -> bool:
    """Check if stdout is redirected or piped to another program."""
    return not sys.stdout.isatty()


def should_format_as_json(force_json: bool = False) -> bool:
    """Determine whether output should be formatted as structured JSON."""
    if force_json:
        return True
    return is_agent_environment() or is_piped()
