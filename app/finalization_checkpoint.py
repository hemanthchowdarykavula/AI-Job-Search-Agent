"""Bounded, restartable verification of real job descriptions and apply links.

Only an existing finalizer can mark a job FINAL_JD_VERIFIED. This module
queues discovery candidates; it never relaxes freshness or live-link checks.
"""
from __future__ import annotations

import json
import os
import time
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory


def _write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_name(path.name + ".tmp")
    staged.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    staged.replace(path)


def _identity(item):
    job = item.get("job") or {}
    source = str(job.get("source") or "")
    external_id = job.get("external_id")
    if external_id:
        return (source, str(external_id))
    return (source, str(job.get("original_url") or job.get("url") or ""),
            str(job.get("title") or ""), str(job.get("company_key") or job.get("company") or ""))


def _load_pending(path):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        return value.get("results", []) if isinstance(value, dict) else []
    except (OSError, ValueError, TypeError):
        return []


def _eligible(items):
    return [item for item in items if isinstance(item, dict)
            and item.get("action") == "ELIGIBLE_FOR_RESUME"
            and isinstance(item.get("job"), dict)]


def _combined(current, previous):
    # Freshly discovered metadata supersedes previous attempts for the same job.
    # Every backlog item goes through the current cycle's live/freshness gates.
    seen = set()
    merged = []
    for item in _eligible(current) + _eligible(previous):
        key = _identity(item)
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
    return merged


def finalize_checkpointed(
    report_path, output_path, finalizer, *, hours=24, now=None, since=None,
    source_hours=None, backlog_path="generated/finalization_backlog.json",
):
    """Process short batches until the budget, then persist the unverified tail.

    Without a scheduled-cycle deadline the original finalizer behavior is
    unchanged (manual/diagnostic runs must not silently truncate results).
    """
    raw = json.loads(Path(report_path).read_text(encoding="utf-8"))
    try:
        deadline = float(os.environ["JOB_CYCLE_DEADLINE_EPOCH"])
    except (KeyError, TypeError, ValueError):
        deadline = None
    options = {"hours": hours, "now": now, "since": since}
    if source_hours is not None:
        options["source_hours"] = source_hours
    if deadline is None:
        return finalizer(report_path, output_path, **options)

    pending = _combined(raw.get("results") or [], _load_pending(backlog_path))
    total = len(pending)
    completed = []
    rejections = []
    errors = []
    processed = 0
    batch_size = max(1, min(8, int(os.getenv("JOB_FINALIZER_BATCH_SIZE", "3"))))
    max_jobs = max(1, int(os.getenv("JOB_FINALIZER_MAX_JOBS", "96")))
    reserve = max(0.0, float(os.getenv("JOB_FINALIZER_RESERVE_SECONDS", "1800")))
    # Prevent starting another multi-request verification when there is not
    # enough time left to finish the batch, prepare resumes, and publish state.
    while pending and processed < max_jobs and time.time() + reserve + 120 < deadline:
        chunk = pending[:batch_size]
        try:
            with TemporaryDirectory(prefix="job-finalization-") as temp:
                chunk_in = Path(temp) / "eligible.json"
                chunk_out = Path(temp) / "finalized.json"
                _write_json(chunk_in, {"results": chunk})
                batch = finalizer(str(chunk_in), str(chunk_out), **options)
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            errors.append(message)
            print("FINALIZATION_BATCH_FAILED: " + message, flush=True)
            traceback.print_exc()
            # Do not discard the failed batch; retry from checkpoint next slot.
            break
        completed.extend(batch.get("results") or [])
        rejections.extend(batch.get("rejections") or [])
        processed += len(chunk)
        pending = pending[len(chunk):]
        # Persist after each complete batch. An interrupted cycle can be
        # reconstructed from the last committed backlog checkpoint.
        _write_json(backlog_path, {"results": pending})
        print(
            f"FINALIZATION_PROGRESS processed={processed}/{total} "
            f"verified={len(completed)} held={len(rejections)} "
            f"deferred={len(pending)}", flush=True
        )

    # Also checkpoint when no candidate could be processed (e.g. budget was
    # already consumed by ATS discovery).
    _write_json(backlog_path, {"results": pending})
    result = {
        "finalized": len(completed),
        "held_or_rejected": len(rejections),
        "results": completed,
        "rejections": rejections,
        "finalization_attempted": processed,
        "finalization_deferred": len(pending),
        "finalization_errors": errors,
        "finalization_total_candidates": total,
        "finalization_limited": bool(pending or errors),
    }
    _write_json(output_path, result)
    print(
        f"FINALIZATION_COMPLETE attempted={processed} verified={len(completed)} "
        f"deferred={len(pending)} errors={len(errors)}", flush=True
    )
    return result
