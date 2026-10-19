from __future__ import annotations

from agent_tool_base.redaction import (
    is_sensitive_key,
    redact_data,
    redact_text,
)


def test_is_sensitive_key():
    assert is_sensitive_key("password") is True
    assert is_sensitive_key("admin_token") is True
    assert is_sensitive_key("api_key") is True
    assert is_sensitive_key("private_key") is True
    assert is_sensitive_key("preshared_key") is True
    assert is_sensitive_key("preshared-key") is True
    assert is_sensitive_key("psk") is True
    assert is_sensitive_key("client_secret") is True

    # Safe keys
    assert is_sensitive_key("public_key") is False
    assert is_sensitive_key("key_id") is False
    assert is_sensitive_key("username") is False
    assert is_sensitive_key("hostname") is False


def test_redact_data():
    payload = {
        "user": "admin",
        "password": "supersecret123",
        "nested": {
            "api_key": "live-key-xyz",
            "public_key": "ssh-ed25519 AAAAC3...",
            "tokens": ["tok1", "tok2"],
        },
        "devices": [
            {"id": "d1", "auth_token": "secret-abc"},
            {"id": "d2", "name": "miner-1"},
        ],
    }

    cleaned = redact_data(payload)
    assert cleaned["user"] == "admin"
    assert cleaned["password"] == "[REDACTED]"
    assert cleaned["nested"]["api_key"] == "[REDACTED]"
    assert cleaned["nested"]["public_key"] == "ssh-ed25519 AAAAC3..."
    assert cleaned["devices"][0]["auth_token"] == "[REDACTED]"
    assert cleaned["devices"][1]["name"] == "miner-1"


def test_redact_text_stream():
    log_line = "Failed request to https://admin:p@ssword123@192.168.1.1/rci with Bearer eyJhbGciOi... and token in query https://api.local/v1?token=xyz123&other=ok"
    redacted = redact_text(log_line)
    assert "https://admin:[REDACTED]@192.168.1.1/rci" in redacted
    assert "Bearer [REDACTED]" in redacted
    assert "?token=[REDACTED]&other=ok" in redacted
    assert "p@ssword123" not in redacted
    assert "xyz123" not in redacted
