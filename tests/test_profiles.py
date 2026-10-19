from __future__ import annotations

from pathlib import Path
import pytest
from agent_tool_base.profiles import DeviceProfile, DeviceRegistry


def test_device_registry_crud(tmp_path: Path):
    reg = DeviceRegistry(service="testctl", config_dir=tmp_path)
    assert reg.list() == []

    p1 = DeviceProfile(
        name="relay",
        host="wifi-relay.crazedns.ru",
        user="petr",
        description="Relay router",
        aliases=["extra", "10.122"],
    )
    p2 = DeviceProfile(
        name="site-110",
        host="10.110.1.1",
        user="admin",
        description="Mining site 110",
        aliases=["110", "10.110"],
    )

    reg.add(p1, make_active=True)
    reg.add(p2)

    profiles = reg.list()
    assert len(profiles) == 2
    assert profiles[0]["name"] == "relay"
    assert profiles[0]["active"] is True
    assert profiles[1]["name"] == "site-110"
    assert profiles[1]["active"] is False

    # Resolution by exact name
    assert reg.resolve("relay").host == "wifi-relay.crazedns.ru"
    assert reg.resolve("@relay").host == "wifi-relay.crazedns.ru"

    # Resolution by alias
    assert reg.resolve("110").name == "site-110"
    assert reg.resolve("@10.110").name == "site-110"
    assert reg.resolve("extra").name == "relay"

    # Active profile default
    assert reg.resolve(None).name == "relay"

    # Switch active
    reg.set_active("110")
    assert reg.resolve(None).name == "site-110"

    # Fuzzy prefix resolution for unknown subnet
    fuzzy = reg.resolve("10.150")
    assert fuzzy.host == "10.150.1.1"

    # Remove
    assert reg.remove("site-110") is True
    assert len(reg.list()) == 1
    # Active automatically fell back to relay
    assert reg.resolve(None).name == "relay"
