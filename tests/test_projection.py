from __future__ import annotations

import pytest
from agentic_ctl_base.exit_codes import ValidationError
from agentic_ctl_base.projection import parse_fields, project_fields


def test_parse_fields_deduplication_and_validation():
    parsed = parse_fields("host.ip, metrics.cpu, host.ip")
    assert parsed == ["host.ip", "metrics.cpu"]

    with pytest.raises(ValidationError, match="forbidden identifier"):
        parse_fields("__proto__.polluted")

    with pytest.raises(ValidationError, match="forbidden identifier"):
        parse_fields("host.__class__")

    with pytest.raises(ValidationError, match="invalid characters"):
        parse_fields("host-ip;drop table")


def test_project_fields_single_dict():
    data = {
        "id": "dev-1",
        "host": {"ip": "192.168.1.1", "mac": "00:11:22:33:44:55"},
        "metrics": {"cpu": 12, "ram": 45},
        "extra": "ignore me",
    }
    projected = project_fields(data, "id,host.ip,metrics.cpu")
    assert projected == {
        "id": "dev-1",
        "host": {"ip": "192.168.1.1"},
        "metrics": {"cpu": 12},
    }


def test_project_fields_parent_winner():
    data = {
        "host": {"ip": "192.168.1.1", "mac": "00:11:22:33:44:55", "dns": "1.1.1.1"},
        "other": 123,
    }
    # When both 'host' and 'host.ip' are requested, 'host' wins and keeps everything inside host
    projected = project_fields(data, "host,host.ip")
    assert projected == {
        "host": {"ip": "192.168.1.1", "mac": "00:11:22:33:44:55", "dns": "1.1.1.1"}
    }


def test_project_fields_envelope_preservation():
    data = {
        "total": 2,
        "page": 1,
        "traceId": "tr-abc-123",
        "items": [
            {"id": "h1", "ip": "10.0.0.1", "status": "up", "secret": "s1"},
            {"id": "h2", "ip": "10.0.0.2", "status": "down", "secret": "s2"},
        ],
    }
    projected = project_fields(data, "id,ip")
    assert projected["total"] == 2
    assert projected["page"] == 1
    assert projected["traceId"] == "tr-abc-123"
    assert projected["items"] == [
        {"id": "h1", "ip": "10.0.0.1"},
        {"id": "h2", "ip": "10.0.0.2"},
    ]


def test_project_fields_lenient_missing_fields():
    data = [
        {"id": "dev-1", "ip": "10.0.0.1", "modem": {"signal": -65}},
        {"id": "dev-2", "ip": "10.0.0.2"},  # No modem field
    ]
    projected = project_fields(data, "id,ip,modem.signal,nonexistent")
    assert projected == [
        {"id": "dev-1", "ip": "10.0.0.1", "modem": {"signal": -65}},
        {"id": "dev-2", "ip": "10.0.0.2"},
    ]
