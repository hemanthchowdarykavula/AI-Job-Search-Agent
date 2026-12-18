from __future__ import annotations

import argparse
import shutil
from pathlib import Path
from urllib.parse import quote

import uvicorn

import app.dashboard as dashboard
from app.job_identity import identity_keys

STATE_DIR = dashboard.STATE_DIR
app = dashboard.app
_ORIGINAL_JOBS = dashboard._jobs
_HISTORY_CACHE: dict = {"signature": None, "rows": []}


def _path_size(path: Path) -> int:
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    if path.is_dir():
        for child in path.rglob("*"):
            if child.is_file():
                try:
                    total += child.stat().st_size
                except OSError:
                    pass
    return total


def _remove_file(path: Path, removed: list[dict]) -> None:
    if not path.exists() or not path.is_file():
        return
    try:
        size = path.stat().st_size
        path.unlink()
        removed.append({"name": str(path.relative_to(STATE_DIR)), "bytes": size})
    except OSError as exc:
        print(f"WARNING: dashboard storage cleanup could not remove {path}: {exc}")


def _history_signature() -> tuple:
    """Cheap change detector for the files that feed the dashboard application list."""
    paths = [dashboard.LEDGER, dashboard.CONFIRMED, dashboard.HIDDEN]
    cycles = dashboard.CYCLES
    if cycles.exists():
        for pattern in ("*_summary.json", "*_summary_acceptance.json", "*_manifest.json", "*_application_queue.json"):
            paths.extend(cycles.glob(pattern))
    signature = []
    for path in sorted(paths, key=lambda value: str(value)):
        try:
            stat = path.stat()
            signature.append((str(path), stat.st_mtime_ns, stat.st_size))
        except OSError:
            signature.append((str(path), 0, 0))
    return tuple(signature)


def _history_identities(row: dict) -> list[str]:
    """Return strong aliases used to collapse the same historical job.

    Stored keys can change between pipeline stages (for example an ATS external
    ID versus a canonical requisition key), so we compare every strong alias.
    Requisition IDs and normalized job URLs are safe cross-stage identities.
    Semantic company/title/location keys are used only when no stronger identity
    exists; otherwise they can collapse separate requisitions with the same role.
    """
    identities: list[str] = []
    explicit = str(
        row.get("key")
        or row.get("job_key")
        or row.get("external_id")
        or row.get("job_id")
        or ""
    ).strip()
    if explicit:
        identities.append(f"key:{explicit}")

    aliases: list[str] = []
    try:
        aliases = identity_keys(row)
    except Exception:
        aliases = []

    strong = [alias for alias in aliases if alias.startswith(("req:", "url:"))]
    identities.extend(strong)
    if not strong and not explicit:
        semantic = [alias for alias in aliases if alias.startswith("semantic:")]
        identities.extend(semantic)
        if not semantic:
            company = str(row.get("company") or row.get("company_name") or "").strip().lower()
            title = str(row.get("title") or row.get("job_title") or "").strip().lower()
            if company or title:
                identities.append(f"name:{company}|{title}")
    return list(dict.fromkeys(identity for identity in identities if identity))


# Historical snapshots are immutable: they record what was READY when the run
# finished, not whether the person subsequently submitted an application.
# Only explicit submission evidence can turn one of these rows into Applied.
HISTORICAL_CUTOFF_CYCLE = "20261103T141000Z"
HISTORICAL_CUTOFF_DATE = "2026-11-03"


def _historical_submissions() -> tuple[list[dict], dict]:
    """Read original mounted-volume submission records without modifying them."""
    roots = (Path("/data/generated"), Path("/data"))
    confirmed = []
    old_jobs = {}
    for root in roots:
        if root.resolve() == Path(STATE_DIR).resolve():
            continue
        path = root / "confirmed_applications.json"
        if path.is_file():
            raw = dashboard._json(path, {"applications": []})
            rows = raw.get("applications", []) if isinstance(raw, dict) else raw
            if isinstance(rows, list):
                confirmed = [row for row in rows if isinstance(row, dict)]
                break
    for root in roots:
        if root.resolve() == Path(STATE_DIR).resolve():
            continue
        path = root / "job_ledger.json"
        if path.is_file():
            raw = dashboard._json(path, {"jobs": {}})
            if isinstance(raw, dict) and isinstance(raw.get("jobs"), dict):
                old_jobs = raw["jobs"]
                break
    return confirmed, old_jobs


def _match_aliases(row: dict) -> list[str]:
    keys = _history_identities(row)
    company = str(row.get("company") or row.get("company_name") or "").strip().casefold()
    title = str(row.get("title") or row.get("job_title") or "").strip().casefold()
    if company and title:
        keys.append(f"company-title:{company}|{title}")
    return list(dict.fromkeys(keys))


def _historical_applied_rows() -> dict[str, list[dict]]:
    """Find explicitly submitted historical jobs, preserving their original run."""
    runs = dashboard._pipeline_runs()
    snapshots = []
    for run in runs:
        cycle = str(run.get("cycle_id") or "")
        if not cycle or cycle > HISTORICAL_CUTOFF_CYCLE:
            continue
        for row in dashboard._cycle_snapshot(cycle):
            if isinstance(row, dict):
                snapshots.append((cycle, row))
    aliases: dict[str, list[int]] = {}
    for index, (_, row) in enumerate(snapshots):
        for alias in _match_aliases(row):
            aliases.setdefault(alias, []).append(index)

    archived_confirmed, old_jobs = _historical_submissions()
    fresh_confirmed = dashboard._confirmed_map()[1]
    confirmed = [*archived_confirmed, *fresh_confirmed]
    applied = {}
    direct_statuses = {"SUBMITTED", "SUBMITTED_CONFIRMED"}
    evidence = []
    for row in confirmed:
        if str(row.get("status") or "SUBMITTED_CONFIRMED").upper() in direct_statuses:
            evidence.append(row)
    for key, row in old_jobs.items():
        if isinstance(row, dict) and str(row.get("application_status") or "").upper() in direct_statuses:
            evidence.append({**row, "job_key": key, "status": row["application_status"]})
    for row in evidence:
        matching = set()
        for alias in _match_aliases({**row, "key": row.get("job_key") or row.get("key") or ""}):
            matching.update(aliases.get(alias, ()))
        # Company/title matching is only a fallback for older confirmed records
        # with missing job ids or changing ATS ids, not proof by itself for
        # ambiguous same-title requisitions.
        if not matching:
            continue
        for index in matching:
            cycle, original = snapshots[index]
            name = str(original.get("company") or original.get("company_name") or "")
            title = str(original.get("title") or original.get("job_title") or "")
            job_key = str(original.get("job_key") or original.get("key") or original.get("external_id") or original.get("job_id") or row.get("job_key") or f"historical:{cycle}:{index}")
            application_time = row.get("submitted_at") or row.get("applied_at")
            status = str(row.get("status") or "SUBMITTED_CONFIRMED")
            item = {
                "key": job_key,
                "company": name or row.get("company") or "Unknown company",
                "title": title or row.get("title") or "Unknown role",
                "status": status,
                "stage": "Applied",
                "source": original.get("source") or row.get("source") or "",
                "portal": dashboard._portal(original),
                "url": original.get("url") or original.get("job_url") or row.get("url") or "",
                "resume": None,
                "resume_url": None,
                "resume_available": False,
                "updated": application_time or row.get("last_seen") or "",
                "created": original.get("created") or original.get("first_seen") or "",
                "location": original.get("location") or row.get("location") or "",
                "pipeline": cycle,
                "applied_at": application_time,
                "reason": row.get("reason") or "",
            }
            applied.setdefault(cycle, []).append(item)
    # All dates and individual pipeline views must show the same submitted jobs.
    result = {}
    for cycle, items in applied.items():
        distinct = {}
        for item in items:
            distinct[item["key"]] = item
        result[cycle] = list(distinct.values())
    print(f"Historical application status recovery: snapshots={len(snapshots)}; confirmed={len(archived_confirmed)}; archived_ledger={len(old_jobs)}; applied={sum(len(v) for v in result.values())}", flush=True)
    return result


_HISTORICAL_APPLIED_CACHE: dict = {"signature": None, "cycles": {}}


def _applied_by_cycle() -> dict[str, list[dict]]:
    root = Path("/data/generated")
    paths = (root / "confirmed_applications.json", root / "job_ledger.json", dashboard.CONFIRMED)
    sig = []
    for path in paths:
        try:
            stat = path.stat()
            sig.append((stat.st_mtime_ns, stat.st_size))
        except OSError:
            sig.append((0, 0))
    signature = tuple(sig)
    if signature != _HISTORICAL_APPLIED_CACHE["signature"]:
        _HISTORICAL_APPLIED_CACHE["cycles"] = _historical_applied_rows()
        _HISTORICAL_APPLIED_CACHE["signature"] = signature
    return _HISTORICAL_APPLIED_CACHE["cycles"]


_ORIGINAL_PIPELINE_JOBS = dashboard._pipeline_jobs


def _pipeline_jobs_applied_only(cycle_id: str) -> list[dict]:
    if cycle_id and cycle_id <= HISTORICAL_CUTOFF_CYCLE:
        return _applied_by_cycle().get(cycle_id, [])
    return _ORIGINAL_PIPELINE_JOBS(cycle_id)


dashboard._pipeline_jobs = _pipeline_jobs_applied_only


def _build_jobs_with_history() -> list[dict]:
    """Retain new live jobs; for pre-November-3 runs display Applied only."""
    out = list(_ORIGINAL_JOBS())
    hidden = dashboard._hidden_keys()
    seen = set()
    for row in out:
        seen.update(_match_aliases(row))
    for items in _applied_by_cycle().values():
        for row in items:
            if str(row.get("key") or "") in hidden:
                continue
            aliases = _match_aliases(row)
            if any(alias in seen for alias in aliases):
                continue
            seen.update(aliases)
            out.append(row)
    out.sort(key=lambda row: row.get("updated") or row.get("applied_at") or row.get("created") or "", reverse=True)
    return out


def _jobs_with_history() -> list[dict]:
    """Return cached dashboard rows; rebuild only when backing state changes."""
    signature = _history_signature()
    if _HISTORY_CACHE.get("signature") == signature:
        return _HISTORY_CACHE.get("rows") or []

    rows = _build_jobs_with_history()
    _HISTORY_CACHE["signature"] = _history_signature()
    _HISTORY_CACHE["rows"] = rows
    return rows


# dashboard.py's routes resolve the module-level _jobs symbol at request time, so
# replacing it here repairs All Dates without duplicating or replacing API routes.
dashboard._jobs = _jobs_with_history



def _restore_prebaseline_pipeline_history() -> None:
    """Show historical cycles through the November 3 reference run, without moving
    or deleting any newer persistent data. The current day's sync writes as normal.
    """
    import re
    from datetime import datetime, timezone
    dest = Path(STATE_DIR) / "cycles"
    dest.mkdir(parents=True, exist_ok=True)
    cutoff = datetime(2026, 11, 3, 14, 10, tzinfo=timezone.utc)
    roots = [Path("/data"), Path("/data/generated"), Path("/data/state"),
             Path("/data/dashboard"), Path("/data/job-agent"), Path("/data/job-dashboard")]
    restored = 0
    inspected = []
    for root in roots:
        source_dir = root / "cycles"
        if not source_dir.is_dir() or source_dir.resolve() == dest.resolve():
            continue
        candidates = list(source_dir.glob("*_summary.json"))
        inspected.append(f"{source_dir}:{len(candidates)}")
        for summary in candidates:
            name = summary.name
            match = re.match(r"^(\d{8}T\d{6}Z)_summary\.json$", name)
            if not match:
                continue
            try:
                timestamp = datetime.strptime(match.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if timestamp > cutoff:
                continue
            cycle_id = match.group(1)
            for item in source_dir.glob(cycle_id + "_*"):
                # The dashboard reads these snapshot files and preserves their
                # original historical run summaries and ready-to-apply rows.
                if item.is_file() and item.suffix == ".json":
                    target = dest / item.name
                    if not target.exists() and not target.is_symlink():
                        try:
                            target.symlink_to(item.resolve())
                            restored += 1
                        except OSError as exc:
                            print(f"History link failed for {item.name}: {exc}", flush=True)
    print(f"November 3 historical restore: linked_files={restored}; searched={inspected}", flush=True)

@app.on_event("startup")
def cleanup_dashboard_persistent_state() -> None:
    """Keep Railway dashboard state bounded without deleting dashboard history."""
    state_dir = Path(STATE_DIR)
    state_dir.mkdir(parents=True, exist_ok=True)
    _restore_prebaseline_pipeline_history()

    removed: list[dict] = []
    _remove_file(state_dir / "seen_jobs.json", removed)

    cycles = state_dir / "cycles"
    if cycles.exists():
        for pattern in ("*_eligible.json", "*_finalized.json"):
            for path in cycles.glob(pattern):
                _remove_file(path, removed)

    storage_breakdown = []
    try:
        for path in sorted(state_dir.iterdir(), key=lambda item: item.name):
            storage_breakdown.append({"name": path.name, "bytes": _path_size(path)})
    except OSError as exc:
        storage_breakdown = [{"error": str(exc)}]

    try:
        usage = shutil.disk_usage(state_dir)
        free_bytes = usage.free
        total_bytes = usage.total
    except OSError:
        free_bytes = None
        total_bytes = None

    removed_bytes = sum(item.get("bytes", 0) for item in removed)
    print(
        "Dashboard mounted-volume cleanup: "
        f"removed_files={len(removed)}; removed_bytes={removed_bytes}; "
        f"free_bytes={free_bytes}; total_bytes={total_bytes}; "
        f"top_level={storage_breakdown}"
    )

    restored = _jobs_with_history()
    stage_counts: dict[str, int] = {}
    for row in restored:
        stage = str(row.get("stage") or "Unknown")
        stage_counts[stage] = stage_counts.get(stage, 0) + 1
    print(
        "Dashboard history recovery: "
        f"rows={len(restored)}; stages={dict(sorted(stage_counts.items()))}; cache=warm"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
