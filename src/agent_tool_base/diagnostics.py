from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import sys
import time
from typing import Any, Callable, Sequence


@dataclass(slots=True)
class DiagnosticIssue:
    """Standardized diagnostic issue across all agentic tools (ATA specification)."""

    code: str
    severity: str = "warn"  # "info", "warn", "crit"
    component: str = "system"
    message: str = ""
    actionable_fix: str = ""
    temporal_class: str = "acute"  # "acute", "chronic", "posture"
    age_sec: float | None = None
    target: str | None = None
    target_meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "code": self.code,
            "severity": self.severity,
            "component": self.component,
            "message": self.message,
            "actionable_fix": self.actionable_fix,
            "temporal_class": self.temporal_class,
        }
        if self.age_sec is not None:
            d["age_sec"] = self.age_sec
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


def filter_issues_by_cadence(
    issues: Sequence[DiagnosticIssue | dict[str, Any]],
    cadence: str = "all",
    chronic_threshold_sec: float = 7200.0,
) -> list[dict[str, Any]]:
    """Filter diagnostic issues based on execution cadence (ATA Section 2.8).

    Cadence modes:
    - 'hot': Excludes 'posture' (static config/security hardening) and 'chronic'
             (issues with age_sec >= chronic_threshold_sec or temporal_class == 'chronic').
             Returns only acute active failures that warrant immediate agent wake-up.
    - 'cold': Returns issues suitable for deep periodic checks (including posture and chronic).
    - 'all': Returns all issues unpartitioned.
    """
    cadence_lower = cadence.lower().strip()
    if cadence_lower in ("all", "any", "full", "deep"):
        return [it.to_dict() if isinstance(it, DiagnosticIssue) else dict(it) for it in issues]

    filtered: list[dict[str, Any]] = []
    for item in issues:
        d = item.to_dict() if isinstance(item, DiagnosticIssue) else dict(item)
        temp_class = str(d.get("temporal_class") or "acute").lower().strip()
        age = d.get("age_sec")
        is_aged = age is not None and isinstance(age, (int, float)) and age >= chronic_threshold_sec

        if cadence_lower in ("hot", "fast"):
            # Hot ring: only acute, non-aged issues
            if temp_class not in ("posture", "chronic") and not is_aged:
                filtered.append(d)
        elif cadence_lower in ("cold", "slow"):
            # Cold ring: posture or chronic issues
            if temp_class in ("posture", "chronic") or is_aged:
                filtered.append(d)
        else:
            filtered.append(d)

    return filtered


def parse_duration_sec(duration_str: str) -> float:
    """Parse human duration string (e.g. '30s', '15m', '4h', '2d', '1w') into seconds.

    Defaults to 14400.0 (4 hours) if empty or invalid.
    """
    s = str(duration_str).strip().lower()
    if not s:
        return 14400.0
    units = {
        "s": 1.0,
        "m": 60.0,
        "h": 3600.0,
        "d": 86400.0,
        "w": 604800.0,
    }
    for unit, factor in units.items():
        if s.endswith(unit):
            try:
                return float(s[:-len(unit)].strip()) * factor
            except ValueError:
                return 14400.0
    try:
        return float(s)
    except ValueError:
        return 14400.0


@dataclass(slots=True)
class DiagnosticSuppression:
    """Acknowledged/muted issue suppression with Time-To-Live (TTL)."""

    fingerprint: str
    expires_at: float
    reason: str = ""
    created_at: float = field(default_factory=time.time)

    @property
    def is_active(self) -> bool:
        return time.time() < self.expires_at

    def to_dict(self) -> dict[str, Any]:
        return {
            "fingerprint": self.fingerprint,
            "expires_at": self.expires_at,
            "reason": self.reason,
            "created_at": self.created_at,
        }


class SuppressionManager:
    """Manages suppression of known diagnostic issues to prevent wakeup storms."""

    def __init__(self, service: str = "agent-tool", config_dir: Path | str | None = None) -> None:
        self.service = service
        if config_dir is not None:
            self.file_path = Path(config_dir) / "suppressions.json"
        else:
            self.file_path = Path.home() / ".config" / service / "suppressions.json"
        self._suppressions: dict[str, DiagnosticSuppression] = {}
        self.load()

    def load(self) -> None:
        """Load suppressions from disk, discarding expired ones."""
        self._suppressions.clear()
        if not self.file_path.is_file():
            return
        try:
            with open(self.file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            now = time.time()
            if isinstance(data, dict):
                for fp, item in data.items():
                    if isinstance(item, dict):
                        exp = float(item.get("expires_at", 0))
                        if exp > now:
                            self._suppressions[fp] = DiagnosticSuppression(
                                fingerprint=fp,
                                expires_at=exp,
                                reason=str(item.get("reason", "")),
                                created_at=float(item.get("created_at", now)),
                            )
        except Exception:
            pass

    def save(self) -> None:
        """Prune expired and save active suppressions with secure 0600 permissions."""
        now = time.time()
        active = {fp: s.to_dict() for fp, s in self._suppressions.items() if s.expires_at > now}
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_file = self.file_path.with_suffix(".tmp")
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(active, f, indent=2)
        try:
            tmp_file.chmod(0o600)
        except OSError:
            pass
        tmp_file.replace(self.file_path)
        try:
            self.file_path.chmod(0o600)
        except OSError:
            pass

    def mute(self, fingerprint: str, duration_sec: float, reason: str = "") -> DiagnosticSuppression:
        """Mute an issue fingerprint for a given TTL in seconds."""
        suppression = DiagnosticSuppression(
            fingerprint=fingerprint,
            expires_at=time.time() + duration_sec,
            reason=reason,
        )
        self._suppressions[fingerprint] = suppression
        self.save()
        return suppression

    def unmute(self, fingerprint: str) -> bool:
        """Remove a suppression by fingerprint."""
        if fingerprint in self._suppressions:
            del self._suppressions[fingerprint]
            self.save()
            return True
        return False

    def is_muted(
        self,
        code: str,
        target: str | None = None,
        component: str | None = None,
    ) -> bool:
        """Check if an issue matches any active suppression pattern."""
        now = time.time()
        candidates: list[str] = []
        if target and code:
            candidates.append(f"{target}:{code}")
        if code:
            candidates.append(code)
            candidates.append(f"code:{code}")
        if target:
            candidates.append(f"target:{target}")
        if component:
            candidates.append(f"component:{component}")

        for cand in candidates:
            supp = self._suppressions.get(cand)
            if supp and supp.expires_at > now:
                return True
        return False

    def partition(
        self,
        issues: Sequence[DiagnosticIssue | dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Partition issues into (active, suppressed)."""
        active: list[dict[str, Any]] = []
        suppressed: list[dict[str, Any]] = []

        for item in issues:
            d = item.to_dict() if isinstance(item, DiagnosticIssue) else dict(item)
            code = str(d.get("code") or "")
            target = str(d.get("target") or d.get("alias") or d.get("host") or "")
            component = str(d.get("component") or "")

            if self.is_muted(code=code, target=target, component=component):
                suppressed.append(d)
            else:
                active.append(d)

        return active, suppressed

    def list_active(self) -> list[DiagnosticSuppression]:
        """List currently active suppressions."""
        now = time.time()
        return [s for s in self._suppressions.values() if s.expires_at > now]

    def reconcile(
        self,
        current_issues: Sequence[DiagnosticIssue | dict[str, Any]],
        inspected_targets: Sequence[str] | set[str] | None = None,
        auto_clear: bool = False,
    ) -> tuple[list[DiagnosticSuppression], list[DiagnosticSuppression]]:
        """Reconcile active suppressions against current detected issues.

        Identifies suppressions whose underlying issues are still active vs
        suppressions that have healed (issue is no longer observed).

        Args:
            current_issues: List of issues detected during the audit.
            inspected_targets: Optional set of target IDs/hosts that were audited.
                If provided, only suppressions tied to these targets (or global)
                are evaluated for healing.
            auto_clear: If True, automatically removes healed suppressions and saves to disk.

        Returns:
            Tuple of (still_active_suppressions, healed_suppressions).
        """
        now = time.time()
        active_supps = [s for s in self._suppressions.values() if s.expires_at > now]
        if not active_supps:
            return [], []

        detected_candidates: set[str] = set()
        for item in current_issues:
            d = item.to_dict() if isinstance(item, DiagnosticIssue) else dict(item)
            code = str(d.get("code") or "")
            target = str(d.get("target") or d.get("alias") or d.get("host") or "")
            component = str(d.get("component") or "")
            if target and code:
                detected_candidates.add(f"{target}:{code}")
            if code:
                detected_candidates.add(code)
                detected_candidates.add(f"code:{code}")
            if target:
                detected_candidates.add(f"target:{target}")
            if component:
                detected_candidates.add(f"component:{component}")

        target_filter = set(inspected_targets) if inspected_targets is not None else None

        still_active: list[DiagnosticSuppression] = []
        healed: list[DiagnosticSuppression] = []

        for supp in active_supps:
            fp = supp.fingerprint
            if target_filter is not None:
                if ":" in fp and not fp.startswith("code:") and not fp.startswith("component:"):
                    prefix = fp.split(":", 1)[0]
                    if prefix.startswith("target:"):
                        prefix = fp.split(":", 1)[1]
                    if prefix not in target_filter:
                        still_active.append(supp)
                        continue

            if fp in detected_candidates:
                still_active.append(supp)
            else:
                healed.append(supp)

        if auto_clear and healed:
            for supp in healed:
                if supp.fingerprint in self._suppressions:
                    del self._suppressions[supp.fingerprint]
            self.save()

        return still_active, healed

