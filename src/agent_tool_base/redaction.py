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


def find_redacted_fields(data: Any, path: str = "") -> list[str]:
    """Recursively identify paths of any redacted placeholders in data structure."""
    findings: list[str] = []
    if isinstance(data, str):
        if data in (REDACTED_VALUE, "[REDACTED PRIVATE KEY]"):
            findings.append(path or "root")
    elif isinstance(data, dict):
        for k, v in data.items():
            current_path = f"{path}.{k}" if path else str(k)
            findings.extend(find_redacted_fields(v, current_path))
    elif isinstance(data, (list, tuple)):
        for idx, item in enumerate(data):
            current_path = f"{path}[{idx}]"
            findings.extend(find_redacted_fields(item, current_path))
    return findings


def assert_no_redacted(data: Any, operation: str = "mutation") -> None:
    """Fail-Safe Guard: prevent sending payloads containing redacted placeholders to live systems."""
    redacted_paths = find_redacted_fields(data)
    if redacted_paths:
        from .exit_codes import CtlError, ExitCode
        paths_str = ", ".join(redacted_paths[:5])
        if len(redacted_paths) > 5:
            paths_str += f" ... (+{len(redacted_paths) - 5} more)"
        raise CtlError(
            ExitCode.VALIDATION_ERROR,
            f"OPSEC Fail-Safe Guard: Refusing to execute {operation}. "
            f"Payload contains redacted placeholder '{REDACTED_VALUE}' at: {paths_str}. "
            f"Aborted to prevent overwriting production credentials with masked values.",
        )


def restore_redacted_values(target: Any, source: Any) -> Any:
    """Recursively replace REDACTED_VALUE in target with real values from source.
    
    Preserves existing secrets when patching partial configs.
    """
    if isinstance(target, dict) and isinstance(source, dict):
        result: dict[str, Any] = {}
        for k, v in target.items():
            if k in source:
                result[k] = restore_redacted_values(v, source[k])
            else:
                result[k] = v
        return result

    if isinstance(target, list) and isinstance(source, list):
        # Match dict items by identifier if available (tag, uuid, id, name)
        result_list: list[Any] = []
        for idx, item in enumerate(target):
            if isinstance(item, dict):
                # Try to find corresponding item in source by key
                matched_source = None
                for id_field in ("tag", "uuid", "id", "name"):
                    if id_field in item:
                        matched_source = next(
                            (s for s in source if isinstance(s, dict) and s.get(id_field) == item[id_field]),
                            None,
                        )
                        if matched_source is not None:
                            break
                if matched_source is None and idx < len(source):
                    matched_source = source[idx]

                if matched_source is not None:
                    result_list.append(restore_redacted_values(item, matched_source))
                else:
                    result_list.append(item)
            else:
                if item in (REDACTED_VALUE, "[REDACTED PRIVATE KEY]") and idx < len(source):
                    result_list.append(source[idx])
                else:
                    result_list.append(item)
        return result_list

    if target in (REDACTED_VALUE, "[REDACTED PRIVATE KEY]"):
        if source not in (REDACTED_VALUE, "[REDACTED PRIVATE KEY]"):
            return source

    return target

