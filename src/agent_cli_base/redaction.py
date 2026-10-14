from __future__ import annotations

import re
from typing import Any

SENSITIVE_KEY_EXACT = {
    "password",
    "passwd",
    "token",
    "secret",
    "api_key",
    "apikey",
    "private_key",
    "privatekey",
    "preshared_key",
    "presharedkey",
    "preshared-key",
    "psk",
    "authorization",
    "auth",
    "credential",
    "credentials",
    "access_token",
    "refresh_token",
}

SENSITIVE_KEY_PATTERNS = [
    re.compile(r"password", re.IGNORECASE),
    re.compile(r"secret", re.IGNORECASE),
    re.compile(r"token", re.IGNORECASE),
    re.compile(r"private[-_]?key", re.IGNORECASE),
    re.compile(r"preshared[-_]?key", re.IGNORECASE),
    re.compile(r"^psk$", re.IGNORECASE),
]

SAFE_KEY_PATTERNS = [
    re.compile(r"public[-_]?key", re.IGNORECASE),
    re.compile(r"key[-_]?id", re.IGNORECASE),
    re.compile(r"id[-_]?key", re.IGNORECASE),
]

REDACTED_VALUE = "[REDACTED]"

# Regex scrubbers for stderr / log text streams
TEXT_SCRUBBERS = [
    # Authorization: Bearer <token>
    (re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE), r"\1[REDACTED]"),
    # HTTP URL basic auth: https://user:pass@host (handles special characters in password)
    (
        re.compile(
            r"(https?://[^\s/@:]+:)(.+?)(@[a-zA-Z0-9.\-_]+(?::[0-9]+)?(?:/|\?|\s|$))",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]\3",
    ),
    # URL query parameters (?token=... / &token=...)
    (
        re.compile(
            r"([?&](?:token|password|secret|api[-_]?key|auth)=)[^&\s]+",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
    # PEM Private Keys
    (
        re.compile(
            r"-----BEGIN [A-Z\s]+PRIVATE KEY-----[\s\S]*?-----END [A-Z\s]+PRIVATE KEY-----"
        ),
        "[REDACTED PRIVATE KEY]",
    ),
]


def is_sensitive_key(key: str) -> bool:
    """Check if a dictionary key represents sensitive information."""
    key_lower = key.lower().strip()
    if key_lower in SENSITIVE_KEY_EXACT:
        return True
    for safe in SAFE_KEY_PATTERNS:
        if safe.search(key_lower):
            return False
    for pattern in SENSITIVE_KEY_PATTERNS:
        if pattern.search(key_lower):
            return True
    return False


def redact_data(data: Any) -> Any:
    """Recursively redact sensitive keys within nested dicts, lists, and tuples."""
    if isinstance(data, dict):
        result: dict[str, Any] = {}
        for k, v in data.items():
            if is_sensitive_key(str(k)):
                result[k] = REDACTED_VALUE
            else:
                result[k] = redact_data(v)
        return result
    if isinstance(data, list):
        return [redact_data(item) for item in data]
    if isinstance(data, tuple):
        return tuple(redact_data(item) for item in data)
    return data


def redact_text(text: str) -> str:
    """Scrub sensitive credentials from a text string (e.g. log line or stderr output)."""
    result = text
    for pattern, repl in TEXT_SCRUBBERS:
        result = pattern.sub(repl, result)
    return result
