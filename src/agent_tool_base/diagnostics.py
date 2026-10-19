from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
import os
import sys
from typing import Any, Callable, Sequence


@dataclass(slots=True)
class DiagnosticIssue:
    """Standardized diagnostic issue across all agentic tools (ATA specification)."""

    code: str
    severity: str = "warn"  # "info", "warn", "crit"
    component: str = "system"
    message: str = ""
    actionable_fix: str = ""
    target: str | None = None
    target_meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "code": self.code,
            "severity": self.severity,
            "component": self.component,
            "message": self.message,
            "actionable_fix": self.actionable_fix,
        }
        if self.target is not None:
            d["target"] = self.target
        if self.target_meta:
            d.update(self.target_meta)
        return d


@dataclass(slots=True)
class GroupedIssues:
    """Group of identical diagnostic issues sharing the same resolution recommendation."""

    code: str
    component: str
    severity: str
    actionable_fix: str
    count: int
    targets: list[str] = field(default_factory=list)
    target_labels: list[str] = field(default_factory=list)
    causes: list[str] = field(default_factory=list)
    raw_issues: list[dict[str, Any]] = field(default_factory=list)


def group_diagnostic_issues(
    issues: Sequence[DiagnosticIssue | dict[str, Any]],
) -> list[GroupedIssues]:
    """Group issues by signature (code, component, severity, actionable_fix).

    Implements ATA Section 2.7 (Grouped Remediation & Deduplicated Actionability)
    to prevent repetitive remediation spam in multi-target and fleet operations.
    """
    groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)

    for item in issues:
        if isinstance(item, DiagnosticIssue):
            d = item.to_dict()
        else:
            d = dict(item)

        code = str(d.get("code") or "UNKNOWN")
        component = str(d.get("component") or "system")
        severity = str(d.get("severity") or "warn").lower()
        fix = str(d.get("actionable_fix") or "").strip()

        key = (code, component, severity, fix)
        groups[key].append(d)

    result: list[GroupedIssues] = []
    for (code, component, severity, fix), items in groups.items():
        targets: list[str] = []
        target_labels: list[str] = []
        causes_set: set[str] = set()
        causes: list[str] = []

        for it in items:
            t = str(it.get("target") or it.get("alias") or it.get("host") or "")
            host = str(it.get("host") or "")
            label = f"{t} ({host})" if host and host != t else t

            if t and t not in targets:
                targets.append(t)
            if label and label not in target_labels:
                target_labels.append(label)

            msg = str(it.get("message") or "").rstrip(": ")
            if msg and msg not in causes_set:
                causes_set.add(msg)
                causes.append(msg)

        result.append(
            GroupedIssues(
                code=code,
                component=component,
                severity=severity,
                actionable_fix=fix,
                count=len(items),
                targets=targets,
                target_labels=target_labels,
                causes=causes,
                raw_issues=items,
            )
        )

    return result


def _style_text(text: str, color: str | None = None, bold: bool = False, use_color: bool = True) -> str:
    """Format text with ANSI escape codes without external dependencies."""
    if not use_color:
        return text
    codes: list[str] = []
    if bold:
        codes.append("1")
    if color == "red":
        codes.append("31")
    elif color == "yellow":
        codes.append("33")
    elif color == "green":
        codes.append("32")
    elif color == "cyan":
        codes.append("36")

    if not codes:
        return text
    return f"\033[{';'.join(codes)}m{text}\033[0m"


def format_grouped_issues(
    issues: Sequence[DiagnosticIssue | dict[str, Any]],
    quiet: bool = False,
    max_inline_targets: int = 8,
    use_color: bool = True,
) -> list[str]:
    """Render diagnostic issues into human-friendly lines with deduplicated remediation advice.

    Adheres strictly to ATA Section 2.7:
    - Lists affected targets compactly.
    - Emits actionable fix exactly ONCE per issue group.
    """
    if not issues:
        return []

    # Check terminal/NO_COLOR environment
    if os.environ.get("NO_COLOR") or not sys.stdout.isatty():
        use_color = False

    grouped = group_diagnostic_issues(issues)
    total_issues = len(issues)
    all_targets: set[str] = set()
    for g in grouped:
        all_targets.update(g.targets)

    lines: list[str] = []
    header_text = f"ATTENTION REQUIRED ({total_issues} issue(s) across {len(all_targets)} target(s)):"
    lines.append(header_text if quiet else _style_text(header_text, color="yellow", bold=True, use_color=use_color))

    for idx, g in enumerate(grouped, start=1):
        sev_color = "red" if g.severity == "crit" else "yellow"
        sev_badge = _style_text(f"[{g.severity.upper()}]", color=sev_color, bold=True, use_color=use_color)

        if g.count == 1:
            item = g.raw_issues[0]
            label = g.target_labels[0] if g.target_labels else "target"
            cause = g.causes[0] if g.causes else item.get("message", "")
            lines.append(f"{idx}. {sev_badge} [{g.code}] ({g.component}) on {label}: {cause}")
            if g.actionable_fix:
                lines.append(f"   Fix: {g.actionable_fix}")
        else:
            lines.append(f"{idx}. {sev_badge} [{g.code}] ({g.component}) — affected {g.count} target(s):")

            # Format targets list
            if len(g.target_labels) <= max_inline_targets:
                targets_str = ", ".join(g.target_labels)
            else:
                sample = ", ".join(g.targets[:max_inline_targets - 2])
                targets_str = f"{sample}, ... and {len(g.targets) - (max_inline_targets - 2)} more ({g.count} total)"
            lines.append(f"   Targets: {targets_str}")

            # Format causes
            if len(g.causes) == 1:
                lines.append(f"   Cause:   {g.causes[0]}")
            elif g.causes:
                for c in g.causes[:3]:
                    lines.append(f"   • {c}")
                if len(g.causes) > 3:
                    lines.append(f"   • ... and {len(g.causes) - 3} more variations")

            # Remediation printed strictly ONCE
            if g.actionable_fix:
                lines.append(f"   Fix:     {g.actionable_fix}")

    return lines


def format_telemetry(
    value: float | int | None,
    unit: str = "",
    placeholder: str = "N/A",
    precision: int | None = 1,
) -> str:
    """Format a telemetry metric honestly without fabricating zeroes for missing measurements.

    Implements ATA Section 2.6 (Honest Telemetry & Zero-Fabrication).
    - If value is None: returns placeholder ('N/A').
    - If value is numeric: formats with unit and precision.
    """
    if value is None:
        return placeholder

    if precision is not None and isinstance(value, float):
        num_str = f"{value:.{precision}f}"
    else:
        num_str = str(value)

    return f"{num_str} {unit}".strip() if unit else num_str


def calculate_fleet_metrics(
    items: Sequence[dict[str, Any]],
    metric_keys: list[str],
    is_online_fn: Callable[[dict[str, Any]], bool] | None = None,
) -> dict[str, Any]:
    """Calculate aggregated metrics (sums, averages) strictly across online entities.

    Prevents dilution of metrics where offline units with None telemetry would
    falsely pull averages to zero or skew totals.
    """
    total_count = len(items)
    if total_count == 0:
        return {
            "total": 0,
            "online": 0,
            "offline": 0,
            "metrics": {k: {"sum": None, "avg": None, "online_count": 0} for k in metric_keys},
        }

    def default_is_online(it: dict[str, Any]) -> bool:
        state = str(it.get("state") or it.get("status") or "").lower()
        return state not in ("offline", "unreachable", "down", "dead")

    check_online = is_online_fn or default_is_online

    online_items = [it for it in items if check_online(it)]
    online_count = len(online_items)
    offline_count = total_count - online_count

    metrics_res: dict[str, Any] = {}
    for key in metric_keys:
        valid_vals = [
            float(it[key])
            for it in online_items
            if it.get(key) is not None and isinstance(it.get(key), (int, float))
        ]
        if valid_vals:
            m_sum = sum(valid_vals)
            m_avg = m_sum / len(valid_vals)
            metrics_res[key] = {
                "sum": round(m_sum, 2),
                "avg": round(m_avg, 2),
                "online_count": len(valid_vals),
            }
        else:
            metrics_res[key] = {
                "sum": None,
                "avg": None,
                "online_count": 0,
            }

    return {
        "total": total_count,
        "online": online_count,
        "offline": offline_count,
        "metrics": metrics_res,
    }
