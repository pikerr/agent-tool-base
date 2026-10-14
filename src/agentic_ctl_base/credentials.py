from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any

from .exit_codes import ConfigurationError
from .streams import Streams


class Credentials:
    """Multi-tier credential resolver: ENV -> System Keyring (graceful) -> Protected file (0600)."""

    def __init__(
        self,
        service: str,
        config_dir: Path | None = None,
        env_var: str | None = None,
        isolated: bool = False,
        file_name: str = "credentials.json",
        streams: Streams | None = None,
    ) -> None:
        self.service = service
        self.config_dir = (
            config_dir or Path(os.environ.get("HOME", os.path.expanduser("~"))) / ".config" / service
        )
        self.env_var = env_var
        self.isolated = isolated
        self.file_name = file_name
        self.streams = streams or Streams()
        self._warned_keyring = False

    @property
    def credentials_file(self) -> Path:
        return self.config_dir / self.file_name

    def get(self, account: str) -> str | None:
        """Resolve secret: Environment first, then Keyring, then 0600 file."""
        # 1. Environment variable
        if self.env_var:
            val = os.environ.get(self.env_var)
            if val:
                return val.strip()

        # 2. System Keyring (optional)
        secret = self._try_keyring_get(account)
        if secret:
            return secret

        # 3. Headless file store (0600)
        return self._read_file_secret(account)

    def set(self, account: str, secret: str) -> str:
        """Store secret in keyring if possible, otherwise in 0600 credentials file."""
        # Try keyring first if not isolated
        if not self.isolated and self._try_keyring_set(account, secret):
            return "keyring"

        # Fallback to file
        store = self._read_store()
        store[account] = {"secret": secret}
        self._write_store(store)
        return "file"

    def delete(self, account: str) -> bool:
        """Delete secret from keyring and file."""
        deleted = False
        if self._try_keyring_delete(account):
            deleted = True

        store = self._read_store()
        if account in store:
            del store[account]
            self._write_store(store)
            deleted = True

        return deleted

    def _read_store(self) -> dict[str, Any]:
        if not self.credentials_file.is_file():
            return {}
        try:
            content = self.credentials_file.read_text(encoding="utf-8")
            data = json.loads(content)
            return data if isinstance(data, dict) else {}
        except Exception:
            raise ConfigurationError(
                f"Failed to parse credentials file: {self.credentials_file}. "
                "Move it aside or fix syntax."
            )

    def _write_store(self, store: dict[str, Any]) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        # Ensure 0700 on config directory
        try:
            self.config_dir.chmod(stat.S_IRWXU)
        except OSError:
            pass

        content = json.dumps(store, indent=2) + "\n"
        # Write securely with 0600 permissions
        file_path = self.credentials_file
        # Write to temporary file in same directory then atomic rename
        tmp_file = self.config_dir / f".tmp_{file_path.name}"
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
        mode = stat.S_IRUSR | stat.S_IWUSR  # 0600
        fd = os.open(tmp_file, flags, mode)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(content)
            tmp_file.replace(file_path)
        finally:
            if tmp_file.is_file():
                try:
                    tmp_file.unlink()
                except OSError:
                    pass

    def _read_file_secret(self, account: str) -> str | None:
        store = self._read_store()
        entry = store.get(account)
        if isinstance(entry, dict) and "secret" in entry:
            return str(entry["secret"])
        return None

    def _try_keyring_get(self, account: str) -> str | None:
        try:
            import keyring
            service_name = f"{self.service}:{self.config_dir}" if self.isolated else self.service
            return keyring.get_password(service_name, account)
        except Exception:
            return None

    def _try_keyring_set(self, account: str, secret: str) -> bool:
        try:
            import keyring
            service_name = f"{self.service}:{self.config_dir}" if self.isolated else self.service
            keyring.set_password(service_name, account, secret)
            return True
        except Exception as exc:
            if not self._warned_keyring:
                self._warned_keyring = True
                self.streams.diagnostic(
                    f"Warning: OS keyring unavailable ({exc}). Using secure file store {self.credentials_file} (0600)"
                )
            return False

    def _try_keyring_delete(self, account: str) -> bool:
        try:
            import keyring
            service_name = f"{self.service}:{self.config_dir}" if self.isolated else self.service
            keyring.delete_password(service_name, account)
            return True
        except Exception:
            return False
