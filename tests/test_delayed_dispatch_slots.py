"""Regression tests for late GitHub Actions dispatch processing."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.schedule_slots import slot_from_dispatch, validate_accepted_slot, slot_already_completed

ET = ZoneInfo("America/New_York")


def test_delayed_dispatch_keeps_original_slot():
    dispatched = datetime(2026, 12, 17, 10, 22, tzinfo=ET)
    started = datetime(2026, 12, 17, 12, 1, tzinfo=ET)
    slot = slot_from_dispatch(dispatched)
    assert slot == "2026-12-17T10:00"
    assert validate_accepted_slot(slot, started) == slot


def test_delayed_dispatch_across_midnight():
    dispatched = datetime(2026, 12, 17, 21, 22, tzinfo=ET)
    started = datetime(2026, 12, 18, 1, 0, tzinfo=ET)
    slot = slot_from_dispatch(dispatched)
    assert slot == "2026-12-17T21:00"
    assert validate_accepted_slot(slot, started) == slot


def test_ignore_out_of_window_and_weekend():
    assert slot_from_dispatch(datetime(2026, 12, 17, 11, 20, tzinfo=ET)) is None
    assert slot_from_dispatch(datetime(2026, 12, 19, 10, 22, tzinfo=ET)) is None


def test_skip_superseded_and_duplicate_slots():
    assert slot_already_completed("2026-12-17T12:30", "2026-12-17T10:00")
    assert slot_already_completed("2026-12-17T10:00", "2026-12-17T10:00")
    assert not slot_already_completed("2026-12-17T10:00", "2026-12-17T12:30")


def test_reject_old_dispatchs():
    slot = "2026-12-15T10:00"
    assert validate_accepted_slot(slot, datetime(2026, 12, 18, 10, 0, tzinfo=ET)) is None
