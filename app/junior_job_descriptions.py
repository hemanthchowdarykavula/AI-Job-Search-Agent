"""Fourth dashboard path: JD-tailored Junior Data Engineer resumes.

Independent, uploaded DOCX authority: never use the senior master profile or
its hard-coded employer/chronology/skill-count contracts. Applications are
manual, and a pasted JD is not asserted to be a verified open vacancy.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import secrets
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from urllib import request
from zipfile import BadZipFile, ZipFile

from docx import Document
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field
from pypdf import PdfReader

from app.junior_seed import seed_default_master
from app import manual_job_links
from app.pasted_job_descriptions import PAGE as SHARED_PASTED_JD_PAGE
from app.pasted_job_descriptions import _authenticate
from app.pdf_export import _find_office, _native_convert

ROOT = Path(__file__).resolve().parents[1]
STATE_DIR = Path(os.getenv("JOB_AGENT_STATE_DIR", ROOT / "generated"))
JUNIOR_DIR = STATE_DIR / "junior_data_engineer"
MASTER_PATH = JUNIOR_DIR / "master.docx"
STATE_FILE = JUNIOR_DIR / "jobs.json"
ARTIFACT_DIR = JUNIOR_DIR / "resumes"
LOCK = threading.RLock()
GENERATION_LOCK = threading.Lock()
router = APIRouter(dependencies=[Depends(_authenticate)])
MAX_DOCX_BYTES = 5 * 1024 * 1024
PROCESSING = {"QUEUED", "GENERATING_RESUME"}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _atomic_write(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_bytes(data)
    os.replace(temp, path)


def _state():
    if STATE_FILE.exists():
        try:
            value = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(value, dict) and isinstance(value.get("jobs"), dict):
                return value
        except (OSError, ValueError):
            pass
    return {"jobs": {}, "version": 1}


def _save(value):
    _atomic_write(STATE_FILE, json.dumps(value, indent=2).encode("utf-8"))


def _ensure_master():
    # Default to the user's saved Dec 3 PDF-derived base; never overwrite a
    # separately uploaded junior DOCX already present on the Railway volume.
    if MASTER_PATH.is_file():
        return
    with LOCK:
        if MASTER_PATH.is_file():
            return
        seeded = seed_default_master()
        if seeded:
            _atomic_write(MASTER_PATH, seeded)


def _master_hash():
    _ensure_master()
    return hashlib.sha256(MASTER_PATH.read_bytes()).hexdigest() if MASTER_PATH.is_file() else None


def _docx_paragraphs(path):
    doc = Document(str(path))
    return [p.text.strip() for p in doc.paragraphs]


def set_master_docx(blob: bytes):
    if not 0 < len(blob) <= MAX_DOCX_BYTES:
        raise ValueError("Upload a DOCX file no larger than 5 MB.")
    if blob[:2] != b"PK":
        raise ValueError("Upload an editable DOCX file, not a PDF or other file.")
    try:
        with ZipFile(io.BytesIO(blob)) as archive:
            if "word/document.xml" not in archive.namelist():
                raise ValueError("This file is not a valid Word document.")
        doc = Document(io.BytesIO(blob))
    except (BadZipFile, OSError, KeyError, ValueError) as exc:
        raise ValueError("Unable to read the DOCX resume.") from exc
    nonempty = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    if len(nonempty) < 5:
        raise ValueError("The uploaded resume needs at least five text paragraphs.")
    with LOCK:
        _atomic_write(MASTER_PATH, blob)
    return {"configured": True, "sha256": hashlib.sha256(blob).hexdigest(),
            "paragraph_count": len(nonempty)}


class JuniorDescription(BaseModel):
    description: str = Field(min_length=60, max_length=50000)
    title: str = Field(default="Junior Data Engineer", max_length=180)
    company: str = Field(default="", max_length=180)
    url: str = Field(default="", max_length=2000)


def _public(row):
    result = {k: v for k, v in row.items() if k not in {"description", "resume_path", "pdf_path"}}
    result["resume_url"] = "/junior-resume/" + row["key"] + "/pdf" if _artifact(row, "pdf") else None
    result["docx_url"] = "/junior-resume/" + row["key"] + "/docx" if _artifact(row, "docx") else None
    return result


def _artifact(row, kind):
    suffix = ".pdf" if kind == "pdf" else ".docx"
    path = Path(str(row.get("pdf_path" if kind == "pdf" else "resume_path") or "")).resolve()
    return path if path.is_file() and path.suffix.lower() == suffix and ARTIFACT_DIR.resolve() in path.parents else None


def add_description(data: JuniorDescription):
    _ensure_master()
    if not MASTER_PATH.is_file():
        raise ValueError("Upload the Junior Data Engineer master resume first.")
    company = data.company.strip() or "Employer Not Specified"
    title = data.title.strip() or "Junior Data Engineer"
    description = data.description.strip()
    url = manual_job_links._normalize_url(data.url) if data.url.strip() else ""
    profile_sha = _master_hash()
    payload = [company.lower(), title.lower(), description, profile_sha]
    digest = hashlib.sha256(json.dumps(payload).encode("utf-8")).hexdigest()[:24]
    key = "junior-jd-" + digest
    with LOCK:
        state = _state()
        if key in state["jobs"]:
            return _public(state["jobs"][key])
        row = {"key": key, "company": company, "title": title,
               "description": description, "url": url,
               "status": "QUEUED", "next_action": None, "error": None,
               "master_sha256": profile_sha, "created_at": _now(),
               "updated_at": _now(), "resume_path": None, "pdf_path": None,
               "posting_verified": False, "application_status": "NOT_STARTED",
               "tailoring_profile": "junior_data_engineer"}
        state["jobs"][key] = row
        _save(state)
    return _public(row)


def _editable_paragraphs(document):
    """Edit only summary/skills prose and actual resume bullets, not identity,
    education, employer names, dates or other chronology.
    """
    chosen = []
    section = ""
    headings = {"SUMMARY", "PROFESSIONAL SUMMARY", "PROFILE", "ABOUT ME",
                "TECHNICAL SKILLS", "SKILLS", "CORE SKILLS", "CORE COMPETENCIES",
                "PROFESSIONAL EXPERIENCE", "EXPERIENCE", "WORK EXPERIENCE",
                "PROJECTS", "ACADEMIC PROJECTS", "PERSONAL PROJECTS",
                "EDUCATION", "CERTIFICATIONS", "PUBLICATIONS"}
    for i, p in enumerate(document.paragraphs):
        value = p.text.strip()
        upper = value.upper().rstrip(":")
        if upper in headings:
            section = upper
            continue
        if not value or re.search(r"\b(?:19|20)\d{2}\b|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b", value, re.I):
            continue
        bullet = value.startswith(("•", "●", "-", "–")) or "list" in (p.style.name or "").lower()
        if section in {"SUMMARY", "PROFESSIONAL SUMMARY", "PROFILE", "ABOUT ME"}:
            if len(value) >= 40:
                chosen.append((i, value))
        elif section in {"TECHNICAL SKILLS", "SKILLS", "CORE SKILLS", "CORE COMPETENCIES"}:
            if len(value) >= 12:
                chosen.append((i, value))
        elif section in {"PROFESSIONAL EXPERIENCE", "EXPERIENCE", "WORK EXPERIENCE",
                         "PROJECTS", "ACADEMIC PROJECTS", "PERSONAL PROJECTS"} and bullet:
            chosen.append((i, value))
    return chosen[:85]


def _openai_edits(jd, original, chosen):
    key = os.getenv("OPENAI_API_KEY") or os.getenv("RESUME_LLM_API_KEY")
    if not key:
        raise RuntimeError("Resume generation API is not configured.")
    model = os.getenv("RESUME_LLM_MODEL") or "gpt-6"
    source_text = "\n".join(f"{i}: {text}" for i, text in enumerate(original) if text)
    allowed = [{"index": i, "text": text} for i, text in chosen]
    system = (
        "You are editing a junior data engineer resume to match a supplied JD. "
        "STRICT FACTUAL EVIDENCE: use ONLY the uploaded source resume. Do not invent "
        "employers, job titles, dates, projects, degrees, tools, cloud services, "
        "responsibilities, seniority, years, numbers, or impact. JD keywords may "
        "appear ONLY when already supported by the source resume. Preserve the "
        "actual meaning and keep equivalent length and bullet count. "
        "Return only JSON: {\"edits\":[{\"index\":0,\"text\":\"...\"}]}. "
        "Use only listed editable paragraph indices. Skip changes you cannot "
        "justify from the source. No markdown."
    )
    message = json.dumps({"target_job": jd, "source_resume_paragraphs": source_text,
                          "editable_paragraphs": allowed}, ensure_ascii=False)
    endpoint = os.getenv("RESUME_LLM_ENDPOINT", "https://api.openai.com/v1/responses")
    body = json.dumps({"model": model, "input": [
        {"role": "system", "content": system},
        {"role": "user", "content": message}], "max_output_tokens": 6500}).encode("utf-8")
    req = request.Request(endpoint, data=body, headers={
        "Authorization": "Bearer " + key, "Content-Type": "application/json",
        "User-Agent": "ai-job-search-junior-resume"}, method="POST")
    with request.urlopen(req, timeout=150) as response:
        payload = json.load(response)
    text = payload.get("output_text") or ""
    if not text:
        text = "".join(
            entry.get("text", "")
            for block in payload.get("output", [])
            for entry in block.get("content", [])
            if entry.get("type") == "output_text"
        )
    text = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    try:
        data = json.loads(text)
        if not isinstance(data["edits"], list):
            raise ValueError("Invalid edit list")
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("AI did not return a usable structured resume draft.") from exc
    return data["edits"]


def _replace_preserving_paragraph_style(p, new):
    """Keep the paragraph formatting, indentation, bullet numbering and first
    run's character styling without changing section geometry or chronology.
    """
    if not p.runs:
        p.add_run(new)
        return
    p.runs[0].text = new
    for run in p.runs[1:]:
        run.text = ""


def _make_resume(row, master_blob):
    original = Document(io.BytesIO(master_blob))
    texts = [p.text.strip() for p in original.paragraphs]
    chosen = _editable_paragraphs(original)
    if not chosen:
        raise RuntimeError("Junior master DOCX has no editable summary/skills/bullet paragraphs.")
    edits = _openai_edits({"company": row["company"], "title": row["title"],
                           "description": row["description"]}, texts, chosen)
    allowed = dict(chosen)
    changes = 0
    for entry in edits:
        if not isinstance(entry, dict):
            continue
        index = entry.get("index")
        text = entry.get("text")
        if type(index) is not int or index not in allowed or not isinstance(text, str):
            continue
        text = " ".join(text.split())
        if len(text) < 8 or len(text) > max(240, int(len(allowed[index]) * 1.6)):
            continue
        # Strong guard against invented years and quantified experience.
        old_numbers = set(re.findall(r"\b\d+(?:\.\d+)?%?\b", allowed[index]))
        new_numbers = set(re.findall(r"\b\d+(?:\.\d+)?%?\b", text))
        if not new_numbers.issubset(old_numbers):
            continue
        _replace_preserving_paragraph_style(original.paragraphs[index], text)
        changes += 1
    if not changes:
        raise RuntimeError("No safe JD-specific edits could be validated; the source resume was not changed.")
    target = ARTIFACT_DIR / row["key"]
    target.mkdir(parents=True, exist_ok=True)
    docx_path = target / "Junior_Data_Engineer_Tailored.docx"
    original.save(docx_path)
    # Unlike the senior-only PDF contract, junior resumes may be 1 or 2 pages
    # depending on the uploaded source. Validate rendering and text preservation.
    pdf_path = target / "Junior_Data_Engineer_Tailored.pdf"
    if not _find_office():
        raise RuntimeError("LibreOffice is required on Railway to produce a validated PDF.")
    ok, reason = _native_convert(docx_path, pdf_path)
    if not ok:
        raise RuntimeError("PDF rendering failed: " + reason)
    pdf = PdfReader(str(pdf_path))
    text = "\n".join(p.extract_text() or "" for p in pdf.pages)
    if not 1 <= len(pdf.pages) <= 3 or len(text.strip()) < 180:
        raise RuntimeError("Generated resume PDF did not pass page/text validation.")
    source = " ".join(texts).lower()
    output = text.lower()
    # An unchanged source header should survive the conversion.
    first = next((p for p in texts if len(p) >= 5), "")
    if first and first[:12].lower() not in output:
        raise RuntimeError("Source resume identity/header was not preserved in PDF.")
    return str(docx_path), str(pdf_path), changes, len(pdf.pages)


def process_description(key):
    """Exact pasted-JD orchestration, with only the candidate base switched.

    Reuses manual_job_links.run_shared_resume_pipeline, including the shared
    report/manifest, generation lock, result schema and artifact routing.
    """
    with GENERATION_LOCK:
        with LOCK:
            state = _state()
            row = state["jobs"].get(key)
            if not row:
                raise HTTPException(404, "Junior job description not found")
            if row["status"] == "RESUME_READY":
                return _public(row)
            row.update({"status": "GENERATING_RESUME", "error": None, "updated_at": _now()})
            _save(state)
            _ensure_master()
            actual_sha = _master_hash()
        try:
            if not actual_sha or actual_sha != row["master_sha256"]:
                raise RuntimeError("Junior master resume has changed. Submit the job description again with the current resume.")
            raw = {
                "external_id": key,
                "company_key": row["company"],
                "company": row["company"],
                "title": row["title"],
                "description": row["description"],
                "url": row.get("url") or None,
                "original_url": row.get("url") or None,
                "description_complete": True,
                "description_usable": True,
                "tailoring_mode": "FULL_JD",
                "force_jd_tailoring": True,
                "source": "pasted_jd",
                "application_route": "PASTED_JD",
                "manual_filters_bypassed": True,
                "posting_verified": False,
                "resume_profile": "junior_data_engineer",
                "master_sha256": actual_sha,
            }
            result = manual_job_links.run_shared_resume_pipeline(
                raw, artifact_dir=ARTIFACT_DIR, work_dir=JUNIOR_DIR / "work"
            )
            ready = result.get("next_action") == "READY_TO_APPLY"
            row.update({
                "status": "RESUME_READY" if ready else result.get("next_action") or "HOLD_RESUME_ERROR",
                "next_action": result.get("next_action"),
                "resume_path": str(result.get("resume_path") or ""),
                "pdf_path": str(result.get("pdf_path") or ""),
                "ats_audit": result.get("ats_audit"),
                "artifact_validation": result.get("artifact_validation"),
                "resume_tailoring_policy": result.get("resume_tailoring_policy"),
                "error": None if ready else (result.get("ats_audit") or {}).get("error")
                         or (result.get("artifact_validation") or {}).get("reason")
                         or "Resume did not pass its content and PDF validation gates.",
            })
        except Exception as exc:
            row.update({"status": "HOLD_RESUME_ERROR", "next_action": "HOLD_RESUME_ERROR",
                        "error": str(exc)})
        row["updated_at"] = _now()
        with LOCK:
            state = _state()
            if key in state["jobs"]:
                current = state["jobs"][key]
                if current.get("application_status") == "SUBMITTED_CONFIRMED":
                    row["application_status"] = "SUBMITTED_CONFIRMED"
                    row["submitted_at"] = current.get("submitted_at")
                state["jobs"][key] = row
                _save(state)
        return _public(row)


@router.on_event("startup")
def recover_interrupted():
    for key, row in _state()["jobs"].items():
        if row.get("status") in PROCESSING:
            with LOCK:
                state = _state()
                if key in state["jobs"]:
                    state["jobs"][key]["status"] = "HOLD_RESUME_ERROR"
                    state["jobs"][key]["error"] = "Generation was interrupted by dashboard deployment; click Retry."
                    _save(state)


@router.get("/api/junior-jds/profile")
def get_profile():
    return {"configured": bool(_master_hash()), "sha256": _master_hash(),
            "source": "user_supplied_pdf_2026_12_03"}


@router.put("/api/junior-jds/profile")
async def upload_profile(req: Request):
    if req.headers.get("content-type", "").split(";")[0].strip() not in {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/octet-stream"
    }:
        raise HTTPException(415, "Please upload an editable .docx Word resume.")
    if int(req.headers.get("content-length") or 0) > MAX_DOCX_BYTES:
        raise HTTPException(413, "Resume must be 5 MB or smaller.")
    blob = await req.body()
    try:
        return set_master_docx(blob)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.get("/api/junior-jds")
def list_jobs():
    rows = [_public(x) for x in _state()["jobs"].values()]
    rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
    return {
        "jobs": rows,
        "counts": {
            "total": len(rows),
            "ready": sum(r["status"] == "RESUME_READY" for r in rows),
            "processing": sum(r["status"] in PROCESSING for r in rows),
            "attention": sum(r["status"] not in PROCESSING | {"RESUME_READY"} for r in rows),
            "applied": sum(r.get("application_status") == "SUBMITTED_CONFIRMED" for r in rows),
        }
    }


@router.post("/api/junior-jds")
def submit(data: JuniorDescription, background: BackgroundTasks):
    try:
        row = add_description(data)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if row["status"] == "QUEUED":
        background.add_task(process_description, row["key"])
    return {"ok": True, "job": row}


@router.post("/api/junior-jds/{key}/retry")
def retry(key: str, background: BackgroundTasks):
    with LOCK:
        state = _state()
        if key not in state["jobs"]:
            raise HTTPException(404, "Junior job description not found")
        row = state["jobs"][key]
        if row["status"] in PROCESSING:
            return {"ok": True, "queued": False}
        if row["status"] == "RESUME_READY":
            return {"ok": True, "queued": False}
        row.update({"status": "QUEUED", "error": None, "updated_at": _now()})
        _save(state)
    background.add_task(process_description, key)
    return {"ok": True, "queued": True}


@router.post("/api/junior-jds/{key}/confirm-submitted")
def confirm_submitted(key: str):
    with LOCK:
        state = _state()
        row = state["jobs"].get(key)
        if row is None:
            raise HTTPException(404, "Junior job description not found")
        if row.get("status") != "RESUME_READY":
            raise HTTPException(409, "Resume is not ready.")
        if not row.get("url"):
            raise HTTPException(409, "Application URL is required before marking applied.")
        row["application_status"] = "SUBMITTED_CONFIRMED"
        row["submitted_at"] = _now()
        row["updated_at"] = _now()
        state["jobs"][key] = row
        _save(state)
    return {"ok": True, "job": _public(row)}


@router.delete("/api/junior-jds/{key}")
def delete(key: str):
    with LOCK:
        state = _state()
        if key not in state["jobs"]:
            raise HTTPException(404, "Junior job description not found")
        state["jobs"].pop(key)
        _save(state)
    if re.fullmatch(r"junior-jd-[0-9a-f]{24}", key):
        shutil.rmtree(ARTIFACT_DIR / key, ignore_errors=True)
    return {"ok": True}


@router.get("/junior-resume/{key}/{kind}")
def download(key: str, kind: str):
    if kind not in {"pdf", "docx"}:
        raise HTTPException(404, "Unsupported resume format")
    row = _state()["jobs"].get(key)
    if not row:
        raise HTTPException(404, "Junior job description not found")
    path = _artifact(row, kind)
    if not path:
        raise HTTPException(404, "Resume artifact is unavailable")
    return FileResponse(path, media_type=("application/pdf" if kind == "pdf" else
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))


# Reuse the EXACT pasted-JD UI workflow, changing only its destination,
# labels and explanatory text for the junior base-resume profile.
PAGE = (
    SHARED_PASTED_JD_PAGE
    .replace("<title>Paste Job Description · Auto Apply</title>",
             "<title>Junior Data Engineer · Auto Apply</title>")
    .replace('<a class="active" href="/pasted-jds">📝 Paste Job Description</a>',
             '<a href="/pasted-jds">📝 Paste Job Description</a>')
    .replace('<a href="/junior-data-engineer">🎓 Junior Data Engineer</a>',
             '<a class="active" href="/junior-data-engineer">🎓 Junior Data Engineer</a>')
    .replace("<main><h1>Paste Job Description</h1>",
             "<main><h1>Junior Data Engineer — Paste Job Description</h1>")
    .replace("Paste any complete job description. This path bypasses job discovery and web extraction,",
             "Paste a junior data engineering job description. This path bypasses job discovery and web extraction,")
    .replace("but uses the same master-resume tailoring, audit, formatting, and DOCX/PDF validation pipeline as the other two paths.",
             "using the same JD processing, audit, formatting, DOCX/PDF validation and dashboard actions as Paste Job Description, with your saved junior resume as the base.")
    .replace("/api/pasted-jds", "/api/junior-jds")
    .replace("Saved descriptions & resumes", "Saved junior descriptions & resumes")
    .replace('placeholder="e.g. Data Engineer on GCP with GenAI"',
             'placeholder="e.g. Junior Data Engineer — SQL and Python"')
)


@router.get("/junior-data-engineer", response_class=HTMLResponse)
def page():
    return HTMLResponse(PAGE)
