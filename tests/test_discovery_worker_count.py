"""Discovery concurrency configuration regression tests."""
from app.discovery import _discovery_worker_count


def test_worker_defaults(monkeypatch):
    monkeypatch.delenv("DISCOVERY_MAX_WORKERS", raising=False)
    assert _discovery_worker_count() == 24


def test_worker_override_and_rate_limit_safety(monkeypatch):
    monkeypatch.setenv("DISCOVERY_MAX_WORKERS", "16")
    assert _discovery_worker_count() == 16
    monkeypatch.setenv("DISCOVERY_MAX_WORKERS", "100")
    assert _discovery_worker_count() == 32
    monkeypatch.setenv("DISCOVERY_MAX_WORKERS", "1")
    assert _discovery_worker_count() == 4


def test_invalid_override_uses_default(monkeypatch):
    monkeypatch.setenv("DISCOVERY_MAX_WORKERS", "not-an-integer")
    assert _discovery_worker_count() == 24
