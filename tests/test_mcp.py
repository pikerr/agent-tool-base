from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pytest

from agent_tool_base import (
    SKILLS_EXTENSION_ID,
    AgenticApp,
    CapturedStreams,
    ConfirmationRequiredError,
    ExitCode,
    McpStdioServer,
    NetworkError,
    OutcomeUnknownError,
    install_skill,
    render_error,
    require_confirmation,
)

SAMPLE_SKILL = """---
name: demotool
description: Demo tool for testing SEP-2640 and link mode.
---

# demotool

Run `demotool diag --json`.
"""


def test_render_error_json_and_retry_flags() -> None:
    net_err = NetworkError("TCP reset on ?token=secret123")
    parsed = json.loads(render_error(net_err, as_json=True))
    assert parsed["error"]["code"] == "network_error"
    assert parsed["error"]["exit_code"] == int(ExitCode.NETWORK_ERROR)
    assert parsed["error"]["retry"]["safe"] is True
    assert "secret123" not in parsed["error"]["message"]

    unknown_err = OutcomeUnknownError("Connection dropped mid-write")
    parsed_unknown = json.loads(render_error(unknown_err, as_json=True))
    assert parsed_unknown["error"]["code"] == "outcome_unknown"
    assert parsed_unknown["error"]["exit_code"] == 14
    assert parsed_unknown["error"]["retry"]["safe"] is False


def test_require_confirmation_raises_exit_7() -> None:
    require_confirmation(True, "reboot router")
    with pytest.raises(ConfirmationRequiredError) as exc_info:
        require_confirmation(False, "reboot router")
    assert exc_info.value.exit_code == ExitCode.CONFIRMATION_REQUIRED


def test_install_skill_link_and_references(tmp_path: Path) -> None:
    src_dir = tmp_path / "pkg_skills" / "demotool"
    refs_dir = src_dir / "references"
    refs_dir.mkdir(parents=True)
    (src_dir / "SKILL.md").write_text(SAMPLE_SKILL, encoding="utf-8")
    (refs_dir / "troubleshoot.md").write_text("# Troubleshoot\n", encoding="utf-8")

    # Copy mode copies SKILL.md + references/
    copy_home = tmp_path / "home_copy"
    installed = install_skill(
        app_name="demotool",
        version="0.3.0",
        skill_content=SAMPLE_SKILL,
        targets=["agents"],
        home_dir=copy_home,
        skill_dir=src_dir,
        link=False,
    )
    assert len(installed) == 1
    assert (installed[0].parent / "references" / "troubleshoot.md").is_file()
    assert 'version: "0.3.0"' in installed[0].read_text(encoding="utf-8")

    # Link mode symlinks directly to src_dir
    link_home = tmp_path / "home_link"
    linked = install_skill(
        app_name="demotool",
        version="0.3.0",
        skill_content=SAMPLE_SKILL,
        targets=["agents"],
        home_dir=link_home,
        skill_dir=src_dir,
        link=True,
    )
    assert linked[0].parent.is_symlink()
    assert linked[0].parent.resolve() == src_dir.resolve()


def test_mcp_stdio_server_tools_and_sep2640_skills(tmp_path: Path) -> None:
    src_dir = tmp_path / "skills" / "demotool"
    (src_dir / "references").mkdir(parents=True)
    (src_dir / "SKILL.md").write_text(SAMPLE_SKILL, encoding="utf-8")
    (src_dir / "references" / "guide.md").write_text("# Guide\n", encoding="utf-8")

    streams = CapturedStreams()
    app = AgenticApp(name="demotool", version="0.3.0", skill_content=SAMPLE_SKILL, streams=streams)
    app.skill_dir = src_dir

    @app.command(name="diag", description="Run diagnostics", mutates=False)
    def diag() -> dict[str, str]:
        return {"status": "ok"}

    server = McpStdioServer(
        name="demotool",
        version="0.3.0",
        schema=app.build_schema(),
        tool_executor=lambda cmd, args: {"status": "ok", "cmd": cmd, "args": args},
        skill_content=SAMPLE_SKILL,
        skill_dir=src_dir,
    )

    # 1. Initialize advertises SEP-2640
    init_resp = server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert init_resp is not None
    assert SKILLS_EXTENSION_ID in init_resp["result"]["capabilities"]["experimental"]

    # 2. tools/list & tools/call
    tools_resp = server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert tools_resp is not None
    assert tools_resp["result"]["tools"][0]["name"] == "diag"
    assert tools_resp["result"]["tools"][0]["annotations"]["readOnlyHint"] is True

    call_resp = server.handle_request({
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "diag", "arguments": {}},
    })
    assert call_resp is not None
    assert call_resp["result"]["isError"] is False
    assert '"status": "ok"' in call_resp["result"]["content"][0]["text"]

    # 3. SEP-2640 skills/list, skills/get (with sha256), resources/read
    list_resp = server.handle_request({"jsonrpc": "2.0", "id": 4, "method": "skills/list"})
    assert list_resp is not None
    assert list_resp["result"]["skills"][0]["uri"] == "skill://demotool/SKILL.md"

    get_resp = server.handle_request({"jsonrpc": "2.0", "id": 5, "method": "skills/get"})
    assert get_resp is not None
    files = {f["path"]: f for f in get_resp["result"]["files"]}
    assert "SKILL.md" in files
    assert "references/guide.md" in files
    assert files["SKILL.md"]["sha256"] == hashlib.sha256(SAMPLE_SKILL.encode("utf-8")).hexdigest()

    read_resp = server.handle_request({
        "jsonrpc": "2.0",
        "id": 6,
        "method": "resources/read",
        "params": {"uri": "skill://demotool/references/guide.md"},
    })
    assert read_resp is not None
    assert read_resp["result"]["contents"][0]["text"] == "# Guide\n"

    # 4. stdio serve loop works end-to-end
    stdin = io.StringIO(json.dumps({"jsonrpc": "2.0", "id": 7, "method": "ping"}) + "\n")
    stdout = io.StringIO()
    server.serve(stdin=stdin, stdout=stdout)
    assert json.loads(stdout.getvalue().strip()) == {"jsonrpc": "2.0", "id": 7, "result": {}}
