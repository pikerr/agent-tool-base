from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path
from agentic_ctl_base.credentials import Credentials


def test_credentials_env_priority(monkeypatch):
    monkeypatch.setenv("TEST_SERVICE_SECRET", "super-secret-token")
    with tempfile.TemporaryDirectory() as tmp_dir:
        creds = Credentials(
            service="testsvc",
            config_dir=Path(tmp_dir),
            env_var="TEST_SERVICE_SECRET",
            isolated=True,
        )
        assert creds.get("admin") == "super-secret-token"


def test_credentials_file_fallback():
    with tempfile.TemporaryDirectory() as tmp_dir:
        cfg_dir = Path(tmp_dir) / "config"
        creds = Credentials(
            service="testsvc",
            config_dir=cfg_dir,
            isolated=True,
        )

        # Store secret
        source = creds.set("admin", "p@ssword99")
        assert source == "file"
        assert creds.credentials_file.is_file()

        # Check permissions (0600 on file)
        mode = creds.credentials_file.stat().st_mode
        assert mode & (stat.S_IRWXG | stat.S_IRWXO) == 0

        # Retrieve secret
        retrieved = creds.get("admin")
        assert retrieved == "p@ssword99"

        # Delete secret
        deleted = creds.delete("admin")
        assert deleted is True
        assert creds.get("admin") is None
