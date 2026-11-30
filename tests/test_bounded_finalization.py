"""Regression tests: early heartbeat ownership and resumable JD verification."""
import json
import time
from datetime import datetime

from app.finalization_checkpoint import finalize_checkpointed
from app.schedule_slots import is_first_dispatch_for_slot, slot_from_dispatch


def _item(n):
    return {
        "action": "ELIGIBLE_FOR_RESUME",
        "eligibility": {"eligible": True},
        "job": {"source": "greenhouse", "external_id": f"example-{n}",
                "title": "Data Engineer", "url": f"https://example.test/{n}"},
    }


def _fake_finalizer(calls):
    def verify(input_path, output_path, **kwargs):
        batch = json.loads(open(input_path, encoding="utf-8").read())["results"]
        calls.append((len(batch), kwargs.get("since")))
        # Only the real finalizer is allowed to assert that a job is open.
        result = {"finalized": len(batch), "held_or_rejected": 0,
                  "results": [{"action": "FINAL_JD_VERIFIED",
                               "job": x["job"], "eligibility": x["eligibility"]}
                              for x in batch], "rejections": []}
        with open(output_path, "w", encoding="utf-8") as stream:
            json.dump(result, stream)
        return result
    return verify


def test_first_heartbeat_only_for_every_eastern_slot():
    # US DST (EDT), EST, and Friday evening crossing UTC midnight.
    times = [
        ("2026-10-30T11:42:10+00:00", True),  # 7:42 EDT
        ("2026-11-30T12:42:10+00:00", True),  # 7:42 EST
        ("2026-11-30T13:07:10+00:00", False),  # 8:07 EST
        ("2026-11-30T13:22:10+00:00", False),  # 8:22 EST
        ("2026-11-30T15:07:10+00:00", True),  # 10:07 EST
        ("2026-11-30T15:22:10+00:00", False),  # 10:22 EST
        ("2026-11-28T02:07:10+00:00", True),  # Friday 21:07 EST
        ("2026-11-28T02:22:10+00:00", False),  # Friday 21:22 EST
    ]
    for instant, expected in times:
        dispatched = datetime.fromisoformat(instant)
        selected = slot_from_dispatch(dispatched)
        assert is_first_dispatch_for_slot(dispatched, selected) is expected


def test_checkpoint_keeps_unverified_tail_and_rechecks_next_cycle(tmp_path, monkeypatch):
    monkeypatch.setenv("JOB_CYCLE_DEADLINE_EPOCH", str(time.time() + 9000))
    monkeypatch.setenv("JOB_FINALIZER_RESERVE_SECONDS", "1200")
    monkeypatch.setenv("JOB_FINALIZER_BATCH_SIZE", "2")
    monkeypatch.setenv("JOB_FINALIZER_MAX_JOBS", "2")
    source = tmp_path / "eligible.json"
    output = tmp_path / "finalized.json"
    backlog = tmp_path / "pending.json"
    source.write_text(json.dumps({"results": [_item(i) for i in range(5)]}), encoding="utf-8")
    calls = []
    result = finalize_checkpointed(
        source, output, _fake_finalizer(calls), backlog_path=backlog,
        since="2026-11-30T10:00:00+00:00",
    )
    assert result["finalized"] == 2
    assert result["finalization_deferred"] == 3
    assert len(json.loads(backlog.read_text())["results"]) == 3
    assert calls == [(2, "2026-11-30T10:00:00+00:00")]

    # Re-discovery of one existing candidate must not duplicate it. Old
    # candidates are still subjected to this cycle's fresh cutoff.
    source.write_text(json.dumps({"results": [_item(2), _item(5)]}), encoding="utf-8")
    monkeypatch.setenv("JOB_FINALIZER_MAX_JOBS", "10")
    calls.clear()
    result = finalize_checkpointed(
        source, output, _fake_finalizer(calls), backlog_path=backlog,
        since="2026-11-30T12:30:00+00:00",
    )
    assert result["finalized"] == 4
    assert result["finalization_deferred"] == 0
    assert all(cutoff == "2026-11-30T12:30:00+00:00" for _, cutoff in calls)
    assert len(json.loads(backlog.read_text())["results"]) == 0


def test_expired_deadline_checkpoint_does_not_claim_verification(tmp_path, monkeypatch):
    monkeypatch.setenv("JOB_CYCLE_DEADLINE_EPOCH", str(time.time() - 10))
    source = tmp_path / "eligible.json"
    output = tmp_path / "finalized.json"
    backlog = tmp_path / "pending.json"
    source.write_text(json.dumps({"results": [_item(1), _item(2)]}), encoding="utf-8")
    result = finalize_checkpointed(
        source, output,
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("Deadline exceeded")),
        backlog_path=backlog,
    )
    assert result["finalized"] == 0
    assert result["finalization_deferred"] == 2
    assert len(json.loads(backlog.read_text())["results"]) == 2
    assert json.loads(output.read_text())["results"] == []


def test_diagnostic_finalization_without_deadline_keeps_original_behavior(tmp_path, monkeypatch):
    monkeypatch.delenv("JOB_CYCLE_DEADLINE_EPOCH", raising=False)
    path = tmp_path / "eligible.json"
    path.write_text(json.dumps({"results": [_item(1)]}), encoding="utf-8")
    calls = []
    result = finalize_checkpointed(path, tmp_path / "finalized.json",
        _fake_finalizer(calls), backlog_path=tmp_path / "backlog.json")
    assert result["finalized"] == 1
    assert calls == [(1, None)]
