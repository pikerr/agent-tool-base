from __future__ import annotations

from agent_tool_base.diagnostics import (
    DiagnosticIssue,
    DiagnosticSuppression,
    SuppressionManager,
    calculate_fleet_metrics,
    filter_issues_by_cadence,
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


def test_filter_issues_by_cadence():
    acute_issue = DiagnosticIssue(
        code="LINK_DOWN",
        severity="crit",
        component="network",
        message="Port 1 disconnected",
        temporal_class="acute",
    )
    posture_issue = DiagnosticIssue(
        code="TELNET_ENABLED",
        severity="info",
        component="services",
        message="Unencrypted telnet active",
        temporal_class="posture",
    )
    chronic_issue = DiagnosticIssue(
        code="OLD_CONNTRACK_DROP",
        severity="warn",
        component="conntrack",
        message="Old unreplied session",
        temporal_class="chronic",
        age_sec=8000,
    )

    all_issues = [acute_issue, posture_issue, chronic_issue]

    # Hot ring: only acute issues, posture and chronic are excluded
    hot = filter_issues_by_cadence(all_issues, cadence="hot")
    assert len(hot) == 1
    assert hot[0]["code"] == "LINK_DOWN"

    # Cold ring: posture and chronic issues
    cold = filter_issues_by_cadence(all_issues, cadence="cold")
    assert len(cold) == 2
    codes = {x["code"] for x in cold}
    assert codes == {"TELNET_ENABLED", "OLD_CONNTRACK_DROP"}

    # Default / all: everything included
    full = filter_issues_by_cadence(all_issues, cadence="all")
    assert len(full) == 3


def test_suppression_manager(tmp_path):
    mgr = SuppressionManager(service="test-tool", config_dir=tmp_path)

    issues = [
        DiagnosticIssue(code="TELNET_ENABLED", target="router-1", component="services"),
        DiagnosticIssue(code="LINK_DOWN", target="router-1", component="network"),
        DiagnosticIssue(code="TELNET_ENABLED", target="router-2", component="services"),
    ]

    # Initially no suppressions
    active, suppressed = mgr.partition(issues)
    assert len(active) == 3
    assert len(suppressed) == 0

    # Mute TELNET_ENABLED specifically on router-1 for 1 hour
    mgr.mute("router-1:TELNET_ENABLED", duration_sec=3600, reason="Testing")
    active, suppressed = mgr.partition(issues)
    assert len(active) == 2
    assert len(suppressed) == 1
    assert suppressed[0]["target"] == "router-1"

    # Reload from disk
    mgr2 = SuppressionManager(service="test-tool", config_dir=tmp_path)
    active2, suppressed2 = mgr2.partition(issues)
    assert len(suppressed2) == 1

    # Unmute
    mgr.unmute("router-1:TELNET_ENABLED")
    active3, suppressed3 = mgr.partition(issues)
    assert len(active3) == 3
    assert len(suppressed3) == 0


def test_suppression_reconcile(tmp_path: Path) -> None:
    mgr = SuppressionManager(service="test-reconcile", config_dir=tmp_path)

    # Setup 2 suppressions: 1 on router-1, 1 on router-2
    mgr.mute("router-1:TELNET_ENABLED", duration_sec=3600, reason="Work in progress")
    mgr.mute("router-2:FAN_STALL", duration_sec=3600, reason="Replacing fan")

    # Current issues only detect TELNET on router-1; FAN_STALL on router-2 is GONE (healed!)
    current_issues = [
        DiagnosticIssue(
            code="TELNET_ENABLED",
            message="Telnet open",
            severity="warn",
            target="router-1",
        )
    ]

    # Reconcile without auto_clear
    still_active, healed = mgr.reconcile(current_issues, auto_clear=False)
    assert len(still_active) == 1
    assert still_active[0].fingerprint == "router-1:TELNET_ENABLED"
    assert len(healed) == 1
    assert healed[0].fingerprint == "router-2:FAN_STALL"
    # Ensure not deleted yet
    assert len(mgr.list_active()) == 2

    # Reconcile with auto_clear=True
    still_active, healed = mgr.reconcile(current_issues, auto_clear=True)
    assert len(healed) == 1
    assert len(mgr.list_active()) == 1
    assert mgr.list_active()[0].fingerprint == "router-1:TELNET_ENABLED"


