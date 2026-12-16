"""Regression checks for bounded, completion-first discovery."""
from concurrent.futures import Future
from datetime import datetime, timezone
from app.discovery import _collect_source_futures, _discovery_deadline


def test_fast_provider_result_is_not_blocked_by_earlier_slow_provider(monkeypatch):
    import time
    now=time.monotonic()
    slow=Future()
    fast=Future()
    fast.set_result([{"external_id":"fast-1","source":"lever"}])
    jobs=[]; errors=[]; health={}
    deferred=_collect_source_futures(
        [(slow,"workday","Slow Employer"),(fast,"lever","Fast Employer")],
        jobs,errors,health,deadline=now+0.02)
    assert deferred==1
    assert [j["external_id"] for j in jobs]==["fast-1"]
    assert health["lever:Fast Employer"]["status"]=="OK"
    assert health["workday:Slow Employer"]["status"]=="ERROR"
    assert errors[0]["error"]=="DISCOVERY_DEADLINE_EXCEEDED"


def test_failed_source_is_recorded_without_losing_successful_results():
    first=Future(); first.set_exception(TimeoutError("company timed out"))
    second=Future(); second.set_result([{"external_id":"valid"}])
    jobs=[]; errors=[]; health={}
    remaining=_collect_source_futures(
        [(first,"career_site","Bad"),(second,"ashby","Good")],
        jobs,errors,health)
    assert remaining==0
    assert jobs==[{"external_id":"valid"}]
    assert health["career_site:Bad"]["status"]=="ERROR"
    assert health["ashby:Good"]["status"]=="OK"


def test_discovery_deadline_preserves_verification_and_dashboard_budget(monkeypatch):
    import time
    monkeypatch.setenv("JOB_CYCLE_DEADLINE_EPOCH",str(time.time()+4000))
    monkeypatch.setenv("JOB_DISCOVERY_MAX_SECONDS","1500")
    deadline=_discovery_deadline()
    assert deadline is not None
    assert 0 < deadline-time.monotonic() <= 1501


def test_manual_discovery_without_cycle_deadline_remains_unbounded(monkeypatch):
    monkeypatch.delenv("JOB_CYCLE_DEADLINE_EPOCH",raising=False)
    assert _discovery_deadline() is None
