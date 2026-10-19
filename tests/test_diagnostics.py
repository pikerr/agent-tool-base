from __future__ import annotations

from agent_tool_base.diagnostics import (
    DiagnosticIssue,
    calculate_fleet_metrics,
    format_grouped_issues,
    format_telemetry,
    group_diagnostic_issues,
)


def test_group_diagnostic_issues_consolidation():
    issues = [
        DiagnosticIssue(
            code="HOST_UNREACHABLE",
            severity="crit",
            component="network",
            message="ConnectTimeout",
            actionable_fix="Check switch port",
            target="dev-1",
            target_meta={"host": "10.0.0.1"},
        ),
        DiagnosticIssue(
            code="HOST_UNREACHABLE",
            severity="crit",
            component="network",
            message="ConnectTimeout",
            actionable_fix="Check switch port",
            target="dev-2",
            target_meta={"host": "10.0.0.2"},
        ),
        DiagnosticIssue(
            code="FAN_RPM_LOW",
            severity="warn",
            component="cooling",
            message="Fan 0 RPM 2400",
            actionable_fix="Clean ducts",
            target="dev-3",
            target_meta={"host": "10.0.0.3"},
        ),
    ]

    grouped = group_diagnostic_issues(issues)
    assert len(grouped) == 2

    # Group 1: HOST_UNREACHABLE with 2 targets
    g1 = grouped[0]
    assert g1.code == "HOST_UNREACHABLE"
    assert g1.count == 2
    assert g1.targets == ["dev-1", "dev-2"]
    assert g1.actionable_fix == "Check switch port"
    assert g1.causes == ["ConnectTimeout"]

    # Group 2: FAN_RPM_LOW with 1 target
    g2 = grouped[1]
    assert g2.code == "FAN_RPM_LOW"
    assert g2.count == 1
    assert g2.targets == ["dev-3"]
    assert g2.actionable_fix == "Clean ducts"


def test_format_grouped_issues_single_remediation():
    issues = [
        {
            "code": "HOST_UNREACHABLE",
            "severity": "crit",
            "component": "network",
            "message": "Connection refused",
            "actionable_fix": "Verify power and cables",
            "target": "node-01",
            "host": "192.168.1.11",
        },
        {
            "code": "HOST_UNREACHABLE",
            "severity": "crit",
            "component": "network",
            "message": "Connection refused",
            "actionable_fix": "Verify power and cables",
            "target": "node-02",
            "host": "192.168.1.12",
        },
    ]

    lines = format_grouped_issues(issues, use_color=False)
    output = "\n".join(lines)

    assert "ATTENTION REQUIRED (2 issue(s) across 2 target(s)):" in output
    assert "affected 2 target(s):" in output
    assert "node-01 (192.168.1.11), node-02 (192.168.1.12)" in output
    assert "Cause:   Connection refused" in output
    # Actionable fix must be printed ONCE
    assert output.count("Fix:     Verify power and cables") == 1


def test_format_telemetry_honest_none():
    # Value is None -> honest placeholder N/A, never fake 0
    assert format_telemetry(None) == "N/A"
    assert format_telemetry(None, unit="TH/s") == "N/A"
    assert format_telemetry(None, unit="W", placeholder="unavailable") == "unavailable"

    # Numeric value -> formatted properly
    assert format_telemetry(102.456, unit="TH/s", precision=2) == "102.46 TH/s"
    assert format_telemetry(3100, unit="W", precision=None) == "3100 W"


def test_calculate_fleet_metrics_honesty():
    # Mix of online and offline items
    items = [
        {"state": "online", "hashrate": 100.0, "power": 3000},
        {"state": "online", "hashrate": 110.0, "power": 3200},
        {"state": "offline", "hashrate": None, "power": None},
    ]

    res = calculate_fleet_metrics(items, metric_keys=["hashrate", "power"])
    assert res["total"] == 3
    assert res["online"] == 2
    assert res["offline"] == 1

    # Averages calculated strictly on online items (210 / 2 = 105.0)
    assert res["metrics"]["hashrate"]["sum"] == 210.0
    assert res["metrics"]["hashrate"]["avg"] == 105.0

    # Power average strictly on online items (6200 / 2 = 3100.0, not 6200 / 3)
    assert res["metrics"]["power"]["sum"] == 6200.0
    assert res["metrics"]["power"]["avg"] == 3100.0


def test_calculate_fleet_metrics_all_offline():
    # All items offline
    items = [
        {"state": "offline", "hashrate": None, "power": None},
        {"state": "unreachable", "hashrate": None, "power": None},
    ]

    res = calculate_fleet_metrics(items, metric_keys=["hashrate", "power"])
    assert res["total"] == 2
    assert res["online"] == 0
    assert res["offline"] == 2

    # Must be None, never fake 0.0
    assert res["metrics"]["hashrate"]["sum"] is None
    assert res["metrics"]["hashrate"]["avg"] is None
    assert res["metrics"]["power"]["sum"] is None
    assert res["metrics"]["power"]["avg"] is None
