from __future__ import annotations

import json
from agent_tool_base.cli import AgenticApp
from agent_tool_base.exit_codes import ExitCode
from agent_tool_base.streams import CapturedStreams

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


def test_introspect_parser():
    import argparse
    from agent_tool_base.cli import introspect_parser

    parser = argparse.ArgumentParser(prog="testctl")
    subparsers = parser.add_subparsers(dest="command")

    users_p = subparsers.add_parser("users", help="Manage users")
    users_sub = users_p.add_subparsers(dest="action")

    u_list = users_sub.add_parser("list", help="List all users")
    u_list.add_argument("--search", "-s", help="Filter by search query")

    u_del = users_sub.add_parser("delete", help="Delete user")
    u_del.add_argument("username", help="Username to delete")
    u_del.add_argument("--yes", "-y", action="store_true", help="Confirm deletion")

    schema = introspect_parser(
        parser,
        app_name="testctl",
        app_alias="tc",
        version="1.0.0",
        description="Test controller",
        projection_map={
            "users list": ["users.id", "users.username", "users.role"],
        },
    )

    assert schema["name"] == "testctl"
    assert schema["alias"] == "tc"
    assert schema["version"] == "1.0.0"

    cmds = {c["name"]: c for c in schema["commands"]}
    assert "users list" in cmds
    assert "users delete" in cmds

    # Verify semantic safety markers
    assert cmds["users list"]["mutates"] is False
    assert cmds["users list"]["local"] is False
    assert cmds["users list"]["projection_fields"] == ["users.id", "users.username", "users.role"]

    assert cmds["users delete"]["mutates"] is True
    del_opts = {o["name"]: o for o in cmds["users delete"]["options"]}
    assert del_opts["--yes"]["takesValue"] is False
    assert del_opts["--yes"]["short"] == "-y"


def test_command_alias_execution_and_schema():
    from agent_tool_base.cli import AgenticApp

    streams = CapturedStreams()
    app = AgenticApp(
        name="mytool",
        version="0.2.0",
        description="Test agentic tool",
        streams=streams,
    )

    @app.command(name="diag", aliases=["doctor"], description="System health diagnosis")
    def diag_cmd():
        return {"status": "ok", "healthy": True}

    # Test primary command
    code = app.run(["diag", "--json"])
    assert code == ExitCode.OK
    res = json.loads(streams.stdout[0])
    assert res["status"] == "ok"

    # Test alias command
    streams.stdout.clear()
    code = app.run(["doctor", "--json"])
    assert code == ExitCode.OK
    res = json.loads(streams.stdout[0])
    assert res["status"] == "ok"

    # Test schema includes aliases
    streams.stdout.clear()
    code = app.run(["schema", "--json"])
    assert code == ExitCode.OK
    schema = json.loads(streams.stdout[0])
    diag_cmd_meta = next(c for c in schema["commands"] if c["name"] == "diag")
    assert diag_cmd_meta["aliases"] == ["doctor"]


