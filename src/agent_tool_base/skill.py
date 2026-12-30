from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

from .exit_codes import ConfigurationError
from .streams import Streams, is_agent_environment

FRONTMATTER_REGEX = re.compile(r"^---\r?\n([\s\S]*?\r?\n)?---\r?\n?", re.MULTILINE)
METADATA_BLOCK_REGEX = re.compile(r"^metadata:[ \t]*\r?\n((?:[ \t]+[^\r\n]*\r?\n?)+)", re.MULTILINE)
SCALAR_VERSION_REGEX = re.compile(r"^[ \t]*version:[ \t]*[\"']?([^\"'\r\n]+)[\"']?[ \t]*$", re.MULTILINE)
SCALAR_NAME_REGEX = re.compile(r"^[ \t]*name:[ \t]*[\"']?([^\"'\r\n]+)[\"']?[ \t]*$", re.MULTILINE)

CHECK_EVERY_SECONDS = 86400  # 24 hours


def extract_skill_name(content: str) -> str | None:
    """Extract skill name from frontmatter."""
    match = FRONTMATTER_REGEX.search(content)
    if not match:
        return None
    fm_body = match.group(1) or ""
    name_match = SCALAR_NAME_REGEX.search(fm_body)
    return name_match.group(1).strip() if name_match else None


def extract_skill_version(content: str) -> str | None:
    """Extract metadata.version or version from frontmatter."""
    match = FRONTMATTER_REGEX.search(content)
    if not match:
        return None
    fm_body = match.group(1) or ""

    # Check inside metadata: block first
    meta_match = METADATA_BLOCK_REGEX.search(fm_body)
    if meta_match:
        meta_body = meta_match.group(1)
        v_match = SCALAR_VERSION_REGEX.search(meta_body)
        if v_match:
            return v_match.group(1).strip()

    # Fallback to top-level version in frontmatter
    v_match = SCALAR_VERSION_REGEX.search(fm_body)
    return v_match.group(1).strip() if v_match else None


def stamp_skill_version(content: str, version: str) -> str:
    """Insert or update metadata.version in SKILL.md frontmatter while preserving all other bytes."""
    match = FRONTMATTER_REGEX.search(content)
    if not match:
        return f"---\nmetadata:\n  version: \"{version}\"\n---\n\n{content}"

    fm_body = match.group(1) or ""
    meta_match = METADATA_BLOCK_REGEX.search(fm_body)

    if meta_match:
        meta_body = meta_match.group(1)
        v_match = SCALAR_VERSION_REGEX.search(meta_body)
        if v_match:
            new_meta = SCALAR_VERSION_REGEX.sub(f"  version: \"{version}\"", meta_body, count=1)
        else:
            new_meta = f"  version: \"{version}\"\n" + meta_body
        new_fm = fm_body[:meta_match.start(1)] + new_meta + fm_body[meta_match.end(1):]
    else:
        # Add metadata: block to frontmatter
        new_fm = fm_body.rstrip("\n") + f"\nmetadata:\n  version: \"{version}\"\n"

    return f"---\n{new_fm}---\n" + content[match.end():]


def get_default_skill_targets(app_name: str, home_dir: Path | None = None) -> list[tuple[str, Path]]:
    """Determine candidate skill directories across supported agent systems."""
    home = home_dir or Path(os.environ.get("HOME", os.path.expanduser("~")))
    candidates = [
        ("gemini", home / ".gemini" / "config" / "skills" / app_name / "SKILL.md"),
        ("claude", home / ".claude" / "skills" / app_name / "SKILL.md"),
        ("agents", home / ".agents" / "skills" / app_name / "SKILL.md"),
    ]
    return candidates


def _install_to_target(
    skill_file: Path,
    stamped_content: str,
    skill_dir: Path | None = None,
    link: bool = False,
) -> Path:
    """Install a skill into a single target SKILL.md path (copy or symlink)."""
    target_dir = skill_file.parent
    if link:
        if skill_dir is None or not skill_dir.is_dir():
            raise ConfigurationError("Cannot use --link without a valid embedded skill directory.")
        target_dir.parent.mkdir(parents=True, exist_ok=True)
        if target_dir.is_symlink() or target_dir.is_file():
            target_dir.unlink()
        elif target_dir.is_dir():
            shutil.rmtree(target_dir)
        target_dir.symlink_to(skill_dir.resolve(), target_is_directory=True)
        return target_dir / "SKILL.md"

    if target_dir.is_symlink():
        target_dir.unlink()
    target_dir.mkdir(parents=True, exist_ok=True)
    skill_file.write_text(stamped_content, encoding="utf-8")

    if skill_dir is not None:
        refs_src = skill_dir / "references"
        if refs_src.is_dir():
            refs_dst = target_dir / "references"
            if refs_dst.exists():
                shutil.rmtree(refs_dst)
            shutil.copytree(refs_src, refs_dst)

    return skill_file


def install_skill(
    app_name: str,
    version: str,
    skill_content: str,
    targets: list[str] | None = None,
    custom_dir: Path | None = None,
    home_dir: Path | None = None,
    skill_dir: Path | None = None,
    link: bool = False,
) -> list[Path]:
    """Install SKILL.md (and optional references/) into agent directories.

    Supports copy mode (stamps metadata.version) and symlink mode (--link).
    """
    stamped_content = stamp_skill_version(skill_content, version)
    written_paths: list[Path] = []

    if custom_dir is not None:
        custom_path = custom_dir if custom_dir.name.endswith(".md") else custom_dir / "SKILL.md"
        written_paths.append(_install_to_target(custom_path, stamped_content, skill_dir=skill_dir, link=link))
        return written_paths

    candidates = get_default_skill_targets(app_name, home_dir)
    target_names = set(targets or ["gemini", "claude", "agents"])

    for name, skill_file in candidates:
        if name in target_names:
            written_paths.append(_install_to_target(skill_file, stamped_content, skill_dir=skill_dir, link=link))

    return written_paths


def check_skill_hint(
    app_name: str,
    app_command: str,
    app_version: str,
    state_file: Path | None = None,
    home_dir: Path | None = None,
) -> str | None:
    """Check if the installed agent skill is outdated and return a one-line hint for stderr.

    Rate-limited to once per 24 hours. Silence on any failure.
    """
    if not is_agent_environment():
        return None

    try:
        home = home_dir or Path(os.environ.get("HOME", os.path.expanduser("~")))
        state_path = state_file or home / ".config" / app_name / "agent_state.json"

        # Check last notice time
        now = time.time()
        if state_path.is_file():
            try:
                state_data = json.loads(state_path.read_text(encoding="utf-8"))
                last_hint = state_data.get("skill_hint_at", 0)
                if now - last_hint < CHECK_EVERY_SECONDS:
                    return None
            except Exception:
                pass

        # Check installed skill versions
        candidates = get_default_skill_targets(app_name, home)
        any_installed = False
        all_up_to_date = True

        for _, skill_file in candidates:
            if skill_file.is_file():
                any_installed = True
                try:
                    installed_ver = extract_skill_version(skill_file.read_text(encoding="utf-8"))
                    if installed_ver != app_version:
                        all_up_to_date = False
                except Exception:
                    all_up_to_date = False

        if any_installed and all_up_to_date:
            return None

        # Write state to throttle
        try:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            current_state: dict[str, Any] = {}
            if state_path.is_file():
                try:
                    current_state = json.loads(state_path.read_text(encoding="utf-8"))
                except Exception:
                    pass
            current_state["skill_hint_at"] = now
            state_path.write_text(json.dumps(current_state), encoding="utf-8")
        except Exception:
            pass

        return f"Hint: run '{app_command} skill install' to update your agent skill to v{app_version}"
    except Exception:
        return None
