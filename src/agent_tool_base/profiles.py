from __future__ import annotations

import json
import os
import stat
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .exit_codes import ConfigurationError, NotFoundError


@dataclass
class DeviceProfile:
    """Represents a managed device or router target."""

    name: str
    host: str
    user: str = "admin"
    port: int | None = None
    ssl: bool | None = None
    description: str = ""
    aliases: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if self.port is None:
            data.pop("port", None)
        if self.ssl is None:
            data.pop("ssl", None)
        return data

    @classmethod
    def from_dict(cls, name: str, data: dict[str, Any]) -> DeviceProfile:
        aliases = data.get("aliases") or []
        if isinstance(aliases, str):
            aliases = [a.strip() for a in aliases.split(",") if a.strip()]
        return cls(
            name=name,
            host=str(data.get("host", "")),
            user=str(data.get("user", "admin")),
            port=data.get("port"),
            ssl=data.get("ssl"),
            description=str(data.get("description", "")),
            aliases=list(aliases),
            extra=data.get("extra") or {},
        )


class DeviceRegistry:
    """Manages multi-target router/device profiles with aliases and fuzzy host resolution."""

    def __init__(
        self,
        service: str,
        config_dir: Path | None = None,
        file_name: str = "routers.json",
    ) -> None:
        self.service = service
        self.config_dir = (
            config_dir or Path(os.environ.get("HOME", os.path.expanduser("~"))) / ".config" / service
        )
        self.file_name = file_name

    @property
    def file_path(self) -> Path:
        return self.config_dir / self.file_name

    def load(self) -> tuple[str | None, dict[str, DeviceProfile]]:
        """Load active profile name and profile map from store."""
        if not self.file_path.is_file():
            return None, {}
        try:
            content = self.file_path.read_text(encoding="utf-8")
            raw = json.loads(content)
            if not isinstance(raw, dict):
                return None, {}
            active = raw.get("active")
            profiles_raw = raw.get("profiles", {})
            profiles: dict[str, DeviceProfile] = {}
            for name, p_data in profiles_raw.items():
                if isinstance(p_data, dict):
                    profiles[name] = DeviceProfile.from_dict(name, p_data)
            return active, profiles
        except Exception as err:
            raise ConfigurationError(
                f"Failed to parse device registry {self.file_path}: {err}"
            ) from err

    def save(self, active: str | None, profiles: dict[str, DeviceProfile]) -> None:
        """Persist registry to file with secure directory permissions."""
        self.config_dir.mkdir(parents=True, exist_ok=True)
        try:
            self.config_dir.chmod(stat.S_IRWXU)
        except OSError:
            pass

        data = {
            "active": active,
            "profiles": {name: p.to_dict() for name, p in profiles.items()},
        }
        content = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        self.file_path.write_text(content, encoding="utf-8")
        try:
            self.file_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass

    def list(self) -> list[dict[str, Any]]:
        """List all profiles with active indicator."""
        active, profiles = self.load()
        result: list[dict[str, Any]] = []
        for name, prof in profiles.items():
            item = prof.to_dict()
            item["active"] = (name == active)
            result.append(item)
        return result

    def get(self, name_or_alias: str) -> DeviceProfile | None:
        """Lookup profile by exact name or alias."""
        query = name_or_alias.lstrip("@").strip().lower()
        _, profiles = self.load()
        # 1. Exact name match
        for name, prof in profiles.items():
            if name.lower() == query:
                return prof
        # 2. Alias match
        for prof in profiles.values():
            if any(a.lower() == query for a in prof.aliases):
                return prof
        return None

    def resolve(self, query: str | None) -> DeviceProfile | None:
        """Resolve target profile from argument or active default with fuzzy IP expansion.

        Resolution order:
        1. Query provided:
           a. Exact name
           b. Alias match
           c. Subnet prefix match (e.g. '10.110' matches alias or host prefix)
           d. Host match in existing profiles
           e. Fallback synthetic profile for raw IP/domain
        2. Query None:
           a. Active profile
           b. Default/first profile
           c. None
        """
        active, profiles = self.load()

        if query:
            clean = query.lstrip("@").strip()
            # a & b: Exact or Alias
            found = self.get(clean)
            if found:
                return found

            # c: Fuzzy Subnet prefix match (e.g. '10.110' -> profile with alias '10.110' or host starting with 10.110.)
            clean_low = clean.lower()
            for prof in profiles.values():
                if prof.host.lower().startswith(f"{clean_low}.") or clean_low in [a.lower() for a in prof.aliases]:
                    return prof

            # If clean looks like a two-octet or three-octet prefix (e.g. 10.110), try 10.110.1.1
            parts = clean.split(".")
            if len(parts) == 2 and all(p.isdigit() for p in parts):
                expanded_host = f"{clean}.1.1"
                for prof in profiles.values():
                    if prof.host == expanded_host:
                        return prof
                # Return synthetic profile for expanded gateway
                return DeviceProfile(name=clean, host=expanded_host, aliases=[clean])

            # d: Host match
            for prof in profiles.values():
                if prof.host.lower() == clean_low:
                    return prof

            # e: Raw IP/domain fallback
            return DeviceProfile(name=clean, host=clean, aliases=[])

        # Query is None: return active or first
        if active and active in profiles:
            return profiles[active]
        if profiles:
            first_key = next(iter(profiles))
            return profiles[first_key]
        return None

    def add(self, profile: DeviceProfile, make_active: bool = False) -> None:
        """Register or update a profile."""
        active, profiles = self.load()
        profiles[profile.name] = profile
        if make_active or active is None:
            active = profile.name
        self.save(active, profiles)

    def set_active(self, name_or_alias: str) -> DeviceProfile:
        """Set the active default profile."""
        prof = self.get(name_or_alias)
        if not prof:
            raise NotFoundError(f"Router profile '{name_or_alias}' not found in registry")
        _, profiles = self.load()
        self.save(prof.name, profiles)
        return prof

    def remove(self, name: str) -> bool:
        """Remove a profile by name."""
        active, profiles = self.load()
        if name in profiles:
            del profiles[name]
            if active == name:
                active = next(iter(profiles)) if profiles else None
            self.save(active, profiles)
            return True
        return False
