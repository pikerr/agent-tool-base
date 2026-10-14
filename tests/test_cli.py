from __future__ import annotations

import json
from agentic_ctl_base.cli import AgenticApp
from agentic_ctl_base.exit_codes import ExitCode
from agentic_ctl_base.streams import CapturedStreams

SAMPLE_SKILL = """---
name: myctl
description: Test CLI skill
metadata:
  version: "0.1.0"
---
# Guide
"""


def test_declarative_cli_execution():
    streams = CapturedStreams()
    app = AgenticApp(
        name="myctl",
        version="0.1.0",
        description="Test agentic CLI",
        skill_content=SAMPLE_SKILL,
        streams=streams,
    )

    @app.command(name="status", description="Get device status", mutates=False, local=True)
    def status_cmd():
        return {
            "device": "router-1",
            "uptime": 3600,
            "secret_token": "hidden123",
            "interfaces": [
                {"name": "eth0", "ip": "192.168.1.1", "mac": "AA:BB:CC"},
                {"name": "wlan0", "ip": "10.0.0.1", "mac": "DD:EE:FF"},
            ],
        }

    # Run without flags: emits json by default since captured
    code = app.run(["status", "--json"])
    assert code == ExitCode.OK
    assert len(streams.stdout) == 1
    output = json.loads(streams.stdout[0])
    assert output["device"] == "router-1"
    # Secret redaction active
    assert output["secret_token"] == "[REDACTED]"

    # Test field projection
    streams.stdout.clear()
    code = app.run(["status", "--fields", "device,interfaces.ip", "--json"])
    assert code == ExitCode.OK
    projected = json.loads(streams.stdout[0])
    assert projected["device"] == "router-1"
    assert "uptime" not in projected
    assert projected["interfaces"] == [{"ip": "192.168.1.1"}, {"ip": "10.0.0.1"}]


def test_schema_json_introspection():
    streams = CapturedStreams()
    app = AgenticApp(
        name="myctl",
        version="0.1.0",
        description="Test agentic CLI",
        streams=streams,
    )

    @app.command(name="reboot", description="Reboot device", mutates=True, local=False)
    def reboot_cmd(force: bool = False):
        return {"rebooting": True}

    code = app.run(["schema", "--json"])
    assert code == ExitCode.OK
    schema = json.loads(streams.stdout[0])
    assert schema["name"] == "myctl"
    reboot_info = next(c for c in schema["commands"] if c["name"] == "reboot")
    assert reboot_info["mutates"] is True
    assert reboot_info["local"] is False


def test_skill_show_subcommand():
    streams = CapturedStreams()
    app = AgenticApp(
        name="myctl",
        version="0.1.0",
        skill_content=SAMPLE_SKILL,
        streams=streams,
    )

    code = app.run(["skill", "show", "--json"])
    assert code == ExitCode.OK
    res = json.loads(streams.stdout[0])
    assert res["name"] == "myctl"
    assert "Test CLI skill" in res["content"]
