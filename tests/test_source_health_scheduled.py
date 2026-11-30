"""Prevent source audits from blocking production and preserve all audited providers."""
import json
import threading
from pathlib import Path

from app import source_health


def test_ats_health_probes_run_concurrently(monkeypatch, tmp_path):
    monkeypatch.setattr(source_health, "ROOT", tmp_path)
    monkeypatch.setattr(source_health, "load_registry", lambda: {})
    monkeypatch.setattr(source_health, "as_discovery_config", lambda _: {})
    monkeypatch.setenv("SOURCE_HEALTH_MAX_WORKERS", "2")
    sources = {
        "greenhouse": [{"company": "Alpha", "board_token": "alpha"}],
        "lever": [{"company": "Beta", "site": "beta"}],
    }
    (tmp_path / "sources.json").write_text(json.dumps(sources), encoding="utf-8")
    both_started = threading.Barrier(2, timeout=5)
    calls = []

    def fake_probe(url, timeout=12, **kwargs):
        calls.append(url)
        both_started.wait()
        return {"status": "ok", "http_status": 200}

    monkeypatch.setattr(source_health, "_probe", fake_probe)
    report = source_health.run("sources.json", timeout=1)
    rows = [r for r in report["sources"] if r["provider"] in {"greenhouse", "lever"}]
    assert len(rows) == 2
    assert all(r["status"] == "ok" and r["http_status"] == 200 for r in rows)
    assert all("_pending_probe" not in r for r in report["sources"])
    assert len(calls) == 2
    assert report["audited_at"]


def test_parallel_audit_keeps_direct_and_fallback_coverage(monkeypatch, tmp_path):
    monkeypatch.setattr(source_health, "ROOT", tmp_path)
    monkeypatch.setattr(source_health, "load_registry", lambda: {})
    monkeypatch.setattr(source_health, "as_discovery_config", lambda _: {})
    cfg = {"ukg": [{"company": "Gamma", "search_url": "https://gamma.test/careers"}],
           "bamboohr": [{"company": "Delta", "search_url": "https://delta.test/jobs"}]}
    (tmp_path / "sources.json").write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setattr(source_health, "_probe", lambda *a, **k: {"status": "ok", "http_status": 200})
    report = source_health.run("sources.json", timeout=1)
    rows = {r["provider"]: r for r in report["sources"]}
    assert rows["ukg"]["coverage_status"] == "DIRECT"
    assert rows["bamboohr"]["coverage_status"] in {"DIRECT_PUBLIC_BOARD", "FALLBACK"}
    assert all("_coverage_mode" not in r for r in report["sources"])


def test_production_audit_is_independent_and_serialized():
    root = Path(__file__).resolve().parents[1]
    workflow = (root / ".github/workflows/daily-discovery.yml").read_text(encoding="utf-8")
    audit = (root / ".github/workflows/source-health-audit.yml").read_text(encoding="utf-8")
    assert "  admission:" in workflow
    assert "  production-cycle:" in workflow
    assert "    needs: admission" in workflow
    assert "    if: needs.admission.outputs.should_run == 'true'" in workflow
    assert "      group: production-job-cycle" in workflow
    assert "      cancel-in-progress: false" in workflow
    assert "python -m app.source_health" not in workflow
    assert "state/source_health_audit.json" in workflow
    assert "python -m app.source_health" in audit
    assert "--output state/source_health_audit.json" in audit
    assert "source-health-audit-" in audit
    assert "state/source_health.json" not in audit
