from __future__ import annotations

import re
from typing import Any

from .exit_codes import ValidationError

FORBIDDEN_PARTS = {
    "__proto__",
    "prototype",
    "constructor",
    "__class__",
    "__dict__",
    "__globals__",
    "__builtins__",
}

PATH_REGEX = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$")

STANDARD_ENVELOPE_KEYS = {
    "total",
    "page",
    "pageSize",
    "page_size",
    "hasMore",
    "has_more",
    "operationId",
    "operation_id",
    "sendId",
    "send_id",
    "traceId",
    "trace_id",
    "status",
}


def parse_fields(value: str | list[str] | None) -> list[str]:
    """Parse comma-separated or list of field paths into a validated list of unique paths."""
    if not value:
        return []
    if isinstance(value, str):
        raw_paths = [p.strip() for p in value.split(",") if p.strip()]
    else:
        raw_paths = [str(p).strip() for p in value if str(p).strip()]

    if len(raw_paths) > 128:
        raise ValidationError("--fields exceeds maximum allowed paths (128)")

    for path in raw_paths:
        if len(path) > 256:
            raise ValidationError(f"--fields path exceeds maximum length (256): {path[:32]}...")
        if not PATH_REGEX.match(path):
            raise ValidationError(
                f"--fields path contains invalid characters: '{path}'. "
                "Use dot-separated alphanumeric identifiers, e.g. 'host.ip,metrics.cpu'"
            )
        parts = path.split(".")
        for part in parts:
            if part in FORBIDDEN_PARTS:
                raise ValidationError(f"--fields path contains forbidden identifier: '{part}'")

    # Deduplicate while preserving order
    unique_paths: list[str] = []
    seen: set[str] = set()
    for p in raw_paths:
        if p not in seen:
            seen.add(p)
            unique_paths.append(p)

    return unique_paths


def _apply_parent_winner(paths: list[str]) -> list[str]:
    """If both 'host' and 'host.ip' are present, 'host' wins and retains everything."""
    # Filter out paths that are children of an existing path in the list
    result: list[str] = []
    for p in paths:
        has_parent = any(p != parent and p.startswith(f"{parent}.") for parent in paths)
        if not has_parent:
            result.append(p)
    return result


def _select_fields_from_dict(
    data: dict[str, Any],
    paths: list[str],
    is_item: bool = False,
) -> dict[str, Any]:
    """Project specified dot-paths from a single dictionary (lenient mode)."""
    if not isinstance(data, dict):
        return data

    # If projecting items inside a list envelope, strip leading 'items.' prefix if present
    effective_paths = [
        p[6:] if (is_item and p.startswith("items.")) else p
        for p in paths
    ]
    effective_paths = _apply_parent_winner(effective_paths)

    result: dict[str, Any] = {}

    # Group paths by top-level segment
    grouped: dict[str, list[str]] = {}
    for path in effective_paths:
        parts = path.split(".", 1)
        head = parts[0]
        tail = parts[1] if len(parts) > 1 else ""
        grouped.setdefault(head, []).append(tail)

    for head, tails in grouped.items():
        if head not in data or data[head] is None:
            continue

        val = data[head]

        # If any path was just 'head' (empty tail), parent won, so copy entire value
        if "" in tails:
            result[head] = val
            continue

        # Otherwise project into nested structure
        sub_paths = [t for t in tails if t]
        if isinstance(val, dict):
            result[head] = _select_fields_from_dict(val, sub_paths, is_item=False)
        elif isinstance(val, list):
            result[head] = [
                _select_fields_from_dict(elem, sub_paths, is_item=True)
                if isinstance(elem, dict)
                else elem
                for elem in val
            ]
        else:
            result[head] = val

    # Always preserve operation/trace identifiers on root objects if present
    for trace_key in ("operationId", "operation_id", "traceId", "trace_id", "sendId"):
        if trace_key in data and trace_key not in result:
            result[trace_key] = data[trace_key]

    return result


def project_fields(data: Any, fields: str | list[str] | None) -> Any:
    """Project specific fields from payload data with envelope preservation and lenient matching.

    Supports:
    - Lists: Projects every element in the list.
    - Dict with 'items' list: Preserves envelope keys (total, page, etc.) and projects elements in 'items'.
    - Single dict: Projects fields from the dict directly.
    - Primitives: Returns as-is.
    """
    if not fields:
        return data

    paths = parse_fields(fields)
    if not paths:
        return data

    if isinstance(data, list):
        return [_select_fields_from_dict(item, paths, is_item=True) for item in data]

    if isinstance(data, dict):
        if "items" in data and isinstance(data["items"], list):
            projected_envelope = {k: v for k, v in data.items() if k != "items"}
            projected_envelope["items"] = [
                _select_fields_from_dict(item, paths, is_item=True)
                for item in data["items"]
            ]
            return projected_envelope

        return _select_fields_from_dict(data, paths, is_item=False)

    return data
