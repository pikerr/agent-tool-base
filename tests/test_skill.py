from __future__ import annotations

import tempfile
from pathlib import Path
from agentic_ctl_base.skill import (
    check_skill_hint,
    extract_skill_name,
    extract_skill_version,
    install_skill,
    stamp_skill_version,
)

SAMPLE_SKILL = """---
name: keenctl
description: Control Keenetic routers
metadata:
  version: "0.1.0"
---

# keenctl guide
Use `keenctl show` to inspect router state.
"""


def test_extract_skill_metadata():
    name = extract_skill_name(SAMPLE_SKILL)
    version = extract_skill_version(SAMPLE_SKILL)
    assert name == "keenctl"
    assert version == "0.1.0"


def test_stamp_skill_version():
    updated = stamp_skill_version(SAMPLE_SKILL, "1.2.3")
    assert 'version: "1.2.3"' in updated
    assert 'version: "0.1.0"' not in updated
    assert "# keenctl guide" in updated


def test_install_skill_custom_dir():
    with tempfile.TemporaryDirectory() as tmp_dir:
        target_dir = Path(tmp_dir) / "custom_skills"
        written = install_skill(
            app_name="keenctl",
            version="0.2.0",
            skill_content=SAMPLE_SKILL,
            custom_dir=target_dir,
        )
        assert len(written) == 1
        assert written[0].is_file()
        content = written[0].read_text(encoding="utf-8")
        assert 'version: "0.2.0"' in content


def test_skill_hint_throttling(monkeypatch):
    monkeypatch.setenv("AI_AGENT", "1")
    with tempfile.TemporaryDirectory() as tmp_dir:
        home = Path(tmp_dir)
        state_file = home / "state.json"

        # First check: returns hint because skill is missing
        hint1 = check_skill_hint(
            app_name="keenctl",
            app_command="keenctl",
            app_version="1.0.0",
            state_file=state_file,
            home_dir=home,
        )
        assert hint1 is not None
        assert "keenctl skill install" in hint1

        # Second check immediately after: throttled (None)
        hint2 = check_skill_hint(
            app_name="keenctl",
            app_command="keenctl",
            app_version="1.0.0",
            state_file=state_file,
            home_dir=home,
        )
        assert hint2 is None
