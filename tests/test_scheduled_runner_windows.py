from datetime import datetime

from app.scheduled_runner import ET, _window_for, _unit_status_name


def _dt(year, month, day, hour):
    return datetime(year, month, day, hour, 0, 0, tzinfo=ET)


def test_monday_morning_catches_weekend_from_friday_close():
    now=_dt(2026,9,21,7)  # Monday
    hours,mode,cutoff=_window_for(now,{"last_successful_scan_at":_dt(2026,9,18,21).isoformat()})
    assert mode=="bootstrap"
    assert cutoff==_dt(2026,9,18,21)
    assert hours==58


def test_tuesday_morning_starts_at_monday_close():
    now=_dt(2026,9,22,7)
    hours,mode,cutoff=_window_for(now,{"last_successful_scan_at":_dt(2026,9,21,21).isoformat()})
    assert mode=="bootstrap"
    assert cutoff==_dt(2026,9,21,21)
    assert hours==10


def test_two_hour_run_uses_last_successful_scan():
    now=_dt(2026,9,22,9)
    hours,mode,cutoff=_window_for(now,{"last_successful_scan_at":_dt(2026,9,22,7).isoformat()})
    assert mode=="incremental"
    assert cutoff==_dt(2026,9,22,7)
    assert hours==2


def test_partial_cycle_uses_last_run_at_instead_of_replaying_stale_global_success():
    now=_dt(2026,9,22,12)
    hours,mode,cutoff=_window_for(now,{
        "last_run_at":_dt(2026,9,22,10).isoformat(),
        "last_successful_scan_at":_dt(2026,9,13,19).isoformat(),
    })
    assert mode=="incremental"
    assert cutoff==_dt(2026,9,22,10)
    assert hours==2


def test_missed_two_hour_run_is_caught_up():
    now=_dt(2026,9,22,11)
    hours,mode,cutoff=_window_for(now,{"last_successful_scan_at":_dt(2026,9,22,7).isoformat()})
    assert mode=="incremental"
    assert cutoff==_dt(2026,9,22,7)
    assert hours==4


def test_first_run_without_state_uses_previous_close():
    monday=_dt(2026,9,21,7)
    hours,mode,cutoff=_window_for(monday,{})
    assert mode=="bootstrap"
    assert cutoff==_dt(2026,9,18,21)
    assert hours==58

    wednesday=_dt(2026,9,23,7)
    hours,mode,cutoff=_window_for(wednesday,{})
    assert mode=="bootstrap"
    assert cutoff==_dt(2026,9,22,21)
    assert hours==10


def test_missed_previous_close_resumes_from_last_success():
    now=_dt(2026,9,22,7)  # Tuesday
    hours,mode,cutoff=_window_for(now,{"last_successful_scan_at":_dt(2026,9,21,17).isoformat()})
    assert mode=="bootstrap"
    assert cutoff==_dt(2026,9,21,17)
    assert hours==14


def test_missed_friday_close_is_not_lost_over_weekend():
    now=_dt(2026,9,21,7)  # Monday
    hours,mode,cutoff=_window_for(now,{"last_successful_scan_at":_dt(2026,9,18,17).isoformat()})
    assert mode=="bootstrap"
    assert cutoff==_dt(2026,9,18,17)
    assert hours==62


def test_dst_weekend_uses_friday_21_eastern_wall_clock():
    # Monday after the November 2026 DST transition.
    now=_dt(2026,11,2,7)
    hours,mode,cutoff=_window_for(now,{})
    assert mode=="bootstrap"
    assert cutoff.hour==21
    assert cutoff.date().isoformat()=="2026-10-30"
    assert cutoff.utcoffset()!=now.replace(day=30,month=10,hour=21).utcoffset() or cutoff.hour==21

def test_structured_source_status_advances_as_ok():
    assert _unit_status_name({"status":"OK","jobs_returned":3})=="OK"
    assert _unit_status_name({"status":"ERROR","jobs_returned":0})=="ERROR"
    assert _unit_status_name("OK")=="OK"


def test_six_week_stale_state_recovers_recent_open_jobs_instead_of_replaying_november():
    from app.scheduled_runner import MAX_STALE_RECOVERY_HOURS
    from datetime import timedelta
    now=_dt(2026,12,16,8)
    stale=_dt(2026,11,4,15)
    hours,mode,cutoff=_window_for(now,{"last_run_at":stale.isoformat(),
                                      "last_completed_slot":"2026-11-04T15:30"})
    assert MAX_STALE_RECOVERY_HOURS==72
    assert mode=="stale_recovery"
    assert cutoff==now-timedelta(hours=72)
    assert hours==72


def test_stale_provider_and_workday_tenant_watermarks_are_bounded(monkeypatch,tmp_path):
    from app import scheduled_runner
    import json
    from datetime import datetime, timedelta
    monkeypatch.setattr(scheduled_runner,"STATE_PATH",tmp_path/"scheduler_state.json")
    monkeypatch.setattr(scheduled_runner,"ROOT",tmp_path)
    (tmp_path/"sources.json").write_text(json.dumps({
        "workday":[{"company":"Example","host":"example.test","tenant":"example","site":"Main"}]
    }),encoding="utf-8")
    (tmp_path/"scheduler_state.json").write_text(json.dumps({
        "last_run_at":"2026-11-04T15:30:00-05:00",
        "last_completed_slot":"2026-11-04T15:30",
        "source_watermarks":{"greenhouse":"2026-11-04T15:30:00-05:00",
                             "workday":"2026-11-04T15:30:00-05:00"},
        "source_unit_watermarks":{"workday:Example":"2026-11-04T15:30:00-05:00"}
    }),encoding="utf-8")
    class FrozenClock(datetime):
        @classmethod
        def now(cls,tz=None):return cls(2026,12,16,8,45,tzinfo=tz)
    monkeypatch.setattr(scheduled_runner,"datetime",FrozenClock)
    monkeypatch.setattr(scheduled_runner,"load_registry",lambda: {})
    monkeypatch.setattr(scheduled_runner,"as_discovery_config",lambda _: {})
    captured={}
    def fake_cycle(**kwargs):
        captured.update(kwargs)
        return {"cycle_id":"bounded","source_status":{"greenhouse":"ERROR","workday":"ERROR"},
                "source_errors":{},"finalization_errors":[]}
    monkeypatch.setattr(scheduled_runner,"run_cycle",fake_cycle)
    result=scheduled_runner.run_scheduled("sources.json",generate_resumes=False,force=True)
    assert captured["source_hours"]["greenhouse"] <= 72.1
    assert captured["source_hours"]["workday"] <= 72.1
    assert captured["source_unit_hours"]["workday:Example"] <= 72.1
    assert result["stale_recovery_window_capped"] is True
    assert result["source_watermarks"]["greenhouse"] != "2026-11-04T15:30:00-05:00"
