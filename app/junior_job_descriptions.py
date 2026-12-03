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
from app.junior_links import restore_junior_links, get_link_config, inspect_hyperlink_relationships
from app.junior_format import STYLE_MARKER, _style, _emphasize, validate_junior_format
from app.reference_resume_formatter import canonical_resume_title
from app.resume_generator import clean_company_name, safe_name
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
OPTIMIZER_VERSION = "junior_evidenced_ats_v2"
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


def _is_corrupted_pdf_reconstruction(path: Path) -> bool:
    """Detect the known v1 PDF parser bug without replacing a valid base."""
    try:
        doc = Document(str(path))
        rows = [p.text.strip() for p in doc.paragraphs]
        incorrect_bullet = any(
            ("list" in (p.style.name or "").lower() or p.text.lstrip().startswith(("•", "●")))
            and any(company in p.text for company in ("Mastercard |", "Arshil Digital Private Limited |"))
            for p in doc.paragraphs
        )
        incorrect_project = any(
            p.text.strip().startswith("Technologies:")
            and any(name in p.text for name in ("Pizza Sales Analysis | GitHub", "Personal Portfolio Website | GitHub"))
            for p in doc.paragraphs
        )
        # v1 also used a centered, tiny, unstyled header unlike the approved
        # Paste Job Description template. Upgrade this known generated layout,
        # but do not overwrite user-authored independent Word templates.
        legacy_header = (
            bool(doc.paragraphs)
            and doc.paragraphs[0].alignment is not None
            and doc.paragraphs[0].alignment == 1
            and "Hemanth" in doc.paragraphs[0].text
            and doc.core_properties.keywords != STYLE_MARKER
        )
        # Previous junior PDF-derived Word versions must be rebuilt with the
        # newly supplied visual reference. User-authored DOCX files are not.
        generated_old_style = (
            (doc.core_properties.keywords or "").startswith("junior_")
            and doc.core_properties.keywords != STYLE_MARKER
        )
        return incorrect_bullet or incorrect_project or legacy_header or generated_old_style
    except (OSError, ValueError):
        return False


def _ensure_master():
    # Rebuild only automatically generated old junior layouts from the user's
    # private junior PDF text, NEVER using the senior resume as content.
    with LOCK:
        if MASTER_PATH.is_file() and not _is_corrupted_pdf_reconstruction(MASTER_PATH):
            return
        seeded = seed_default_master()
        if not seeded:
            return
        previous = MASTER_PATH.read_bytes() if MASTER_PATH.is_file() else None
        previous_generated = False
        if previous:
            try:
                old_doc = Document(io.BytesIO(previous))
                previous_generated = (old_doc.core_properties.keywords or "").startswith("junior_")
            except (OSError, ValueError):
                pass
            backup = JUNIOR_DIR / "master_before_pdf_parser_repair.docx"
            if not backup.is_file():
                _atomic_write(backup, previous)
        _atomic_write(MASTER_PATH, seeded)
        # Existing JDs still reference the prior generated DOCX hash. Migrate
        # ONLY a known generated junior version, preserving user input and
        # application history so they may simply click Retry.
        if previous and previous_generated:
            old_sha = hashlib.sha256(previous).hexdigest()
            new_sha = hashlib.sha256(seeded).hexdigest()
            if old_sha != new_sha:
                state = _state()
                changed = False
                for row in state["jobs"].values():
                    if row.get("master_sha256") == old_sha:
                        row["master_sha256"] = new_sha
                        row["base_resume_parser_repaired"] = True
                        changed = True
                if changed:
                    _save(state)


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


def _flag_outdated_format_results():
    """Invalidate only old ready artifacts after shared-format upgrades.

    Keep the saved JD, application history and existing files. The dashboard
    then offers Retry, which regenerates the new layout and employer/title
    filename without requiring the description or resume to be uploaded again.
    """
    with LOCK:
        state = _state()
        changed = False
        for row in state["jobs"].values():
            if (row.get("status") == "RESUME_READY"
                    and (row.get("format_version") != STYLE_MARKER or row.get("optimizer_version") != OPTIMIZER_VERSION)):
                row["status"] = "HOLD_FORMAT_UPDATE"
                row["next_action"] = "HOLD_FORMAT_UPDATE"
                row["error"] = ("Previous result predates current formatting or ATS optimization. "
                                "Click Retry to regenerate using the saved JD and junior base resume.")
                row["updated_at"] = _now()
                changed = True
        if changed:
            _save(state)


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


def _openai_edits(jd, original, chosen, feedback=None):
    """Use the same structured Responses API settings as production tailoring.

    Earlier junior requests omitted JSON-mode and configured reasoning /
    service-tier settings. Some production models consequently returned
    unusable free-form text or exhausted the small hard-coded token budget.
    """
    from app.llm_resume_writer import (
        _extract_output_text, DEFAULT_MODEL, DEFAULT_MAX_OUTPUT_TOKENS,
    )
    key = os.getenv("OPENAI_API_KEY") or os.getenv("RESUME_LLM_API_KEY")
    if not key:
        raise RuntimeError("Resume generation API is not configured.")
    model = os.getenv("RESUME_LLM_MODEL", DEFAULT_MODEL)
    endpoint = os.getenv("RESUME_LLM_ENDPOINT", "https://api.openai.com/v1/responses")
    source_text = "\n".join(f"{i}: {text}" for i, text in enumerate(original) if text)
    allowed = [{"index": i, "text": text} for i, text in chosen]
    instruction = (
        "Tailor this saved Junior Data Engineer resume to the supplied JD. "
        "The actual uploaded resume is the factual authority: never invent "
        "employers, dates, degree, projects, tools, responsibilities, numerical "
        "outcomes, years of experience, or certifications. Match material JD "
        "requirements only when substantiated in the source. Keep all employer "
        "names, chronology, projects, education, headings and paragraph counts. "
        "Return ONLY a JSON object with an 'edits' array, each item containing "
        "an integer editable paragraph index and its rewritten string. "
        "Retain truthful experience, concise bullets and the source format. "
        "Optimize against the actual JD instead of copying JD keywords into "
        "unsupported experience: prioritize substantiated requirements in "
        "summary, skills, and matching project/employer bullets. "
        "Use exact relevant terminology only where the source already "
        "demonstrates that skill. If a requirement is absent, omit it."
    )
    prompt = {
        "task": instruction,
        "target_job": jd,
        "source_resume_paragraphs": source_text,
        "editable_paragraphs": allowed,
        "previously_uploaded_base": True,
        "optimization_feedback": feedback or {},
        "ats_target": 95,
        "priority": "restate evidenced JD competencies in the relevant resume sections",
    }
    # Mirror the shared pipeline's body format and model settings rather than
    # using a second, incompatible ad-hoc Responses API implementation.
    from app import llm_resume_writer as writer
    from urllib import error as http_error
    preferred_tier = os.getenv("RESUME_LLM_SERVICE_TIER", writer.DEFAULT_SERVICE_TIER)
    tiers = [preferred_tier] + (["default"] if preferred_tier == "flex" else [])
    response_payload = None
    for pos, tier in enumerate(tiers):
        body = json.dumps({
            "model": model,
            "instructions": instruction,
            "input": "Return one valid JSON object only.\\n" + json.dumps(prompt, ensure_ascii=False),
            "reasoning": {"effort": os.getenv("RESUME_LLM_REASONING_EFFORT", writer.DEFAULT_REASONING_EFFORT)},
            "service_tier": tier,
            "max_output_tokens": int(os.getenv("RESUME_LLM_MAX_OUTPUT_TOKENS", str(DEFAULT_MAX_OUTPUT_TOKENS))),
            "text": {"format": {"type": "json_object"}},
        }, ensure_ascii=False).encode("utf-8")
        req = request.Request(endpoint, data=body, headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
        }, method="POST")
        try:
            with request.urlopen(req, timeout=180) as response:
                response_payload = json.loads(response.read().decode("utf-8"))
            break
        except http_error.HTTPError as exc:
            details = exc.read().decode("utf-8", errors="replace")
            if pos == 0 and writer._flex_unavailable(exc.code, details, tier) and len(tiers) > 1:
                continue
            raise RuntimeError(f"Resume API HTTP {exc.code}: {details[:500]}") from exc
        except http_error.URLError as exc:
            raise RuntimeError(f"Resume API connection error: {exc.reason}") from exc
    if not response_payload:
        raise RuntimeError("Resume API did not return a response.")
    answer = (_extract_output_text(response_payload) or "").strip()
    if not answer:
        raise RuntimeError("Resume API returned empty text. Check model output-token budget and reasoning settings.")
    answer = answer.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    try:
        structured = json.loads(answer)
        edits = structured.get("edits")
        if not isinstance(edits, list):
            raise ValueError("Missing edits array")
    except (ValueError, TypeError, AttributeError) as exc:
        raise RuntimeError("Resume API did not return the required structured edits.") from exc
    return edits

def _replace_preserving_paragraph_style(p, new):
    """Keep template paragraph geometry and regenerate selective bold runs.

    The previous version put ALL rewritten text in the first run, stripping
    selective tool highlights and sometimes bolding an entire technical row.
    """
    from docx.shared import Pt
    style = _style()
    old = p.text.strip()
    for run in p.runs:
        run.text = ""
    if ":" in new and ":" in old and old.split(":", 1)[0].strip() == new.split(":", 1)[0].strip():
        label, rest = new.split(":", 1)
        r = p.add_run(label + ":")
        r.bold = True
        r.font.name = "Calibri"
        r.font.size = Pt(style["body_pt"])
        r = p.add_run(rest)
        r.font.name = "Calibri"
        r.font.size = Pt(style["body_pt"])
    else:
        segments = _emphasize(new, 6 if len(new) > 150 else 2)
        for value, strong in segments:
            r = p.add_run(value)
            r.bold = strong
            r.font.name = "Calibri"
            r.font.size = Pt(style["summary_pt"] if len(new) > 150 and
                             not ("list" in (p.style.name or "").lower()) else style["body_pt"])


def _make_resume(row, master_blob, feedback=None):
    original = Document(io.BytesIO(master_blob))
    texts = [p.text.strip() for p in original.paragraphs]
    chosen = _editable_paragraphs(original)
    if not chosen:
        raise RuntimeError("Junior master DOCX has no editable summary/skills/bullet paragraphs.")
    jd = {"company": row["company"], "title": row["title"],
          "description": row["description"]}
    # The first draft has the same call signature as older generators; later
    # attempts receive a focused ATS gap report, but may edit only factual
    # source-supported skills.
    edits = (_openai_edits(jd, texts, chosen, feedback=feedback)
             if feedback else _openai_edits(jd, texts, chosen))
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
    # SAME naming convention as Paste Job Description (senior renderer):
    # Hemanth_Kavula_{Employer}_{Position}.docx/pdf
    stem = (
        "Hemanth_Kavula_"
        + safe_name(clean_company_name(row.get("company") or "Employer Not Specified"))
        + "_"
        + safe_name(canonical_resume_title(row.get("title") or "Junior Data Engineer"))
    )
    docx_path = target / (stem + ".docx")
    # Ensure that the source junior PDF's real GitHub, certification and
    # publication URLs survive any text edits. Never use the senior PDF links.
    restore_junior_links(original)
    original.save(docx_path)
    if get_link_config() and any(" | GitHub" in value for value in texts):
        linked = inspect_hyperlink_relationships(docx_path)
        if not linked["has_projects"]:
            raise RuntimeError("Junior resume project links were not embedded as clickable links.")
    format_check = validate_junior_format(docx_path)
    if not format_check["passed"]:
        raise RuntimeError("Junior resume differs from approved Paste JD Word format: "
                           + "; ".join(format_check["reasons"]))
    # Unlike the senior-only PDF contract, junior resumes may be 1 or 2 pages
    # depending on the uploaded source. Validate rendering and text preservation.
    pdf_path = target / (stem + ".pdf")
    if not _find_office():
        raise RuntimeError("LibreOffice is required on Railway to produce a validated PDF.")
    ok, reason = _native_convert(docx_path, pdf_path)
    if not ok:
        raise RuntimeError("PDF rendering failed: " + reason)
    pdf = PdfReader(str(pdf_path))
    text = "\n".join(p.extract_text() or "" for p in pdf.pages)
    if len(pdf.pages) != 2 or len(text.strip()) < 180:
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
            if (row["status"] == "RESUME_READY" and row.get("format_version") == STYLE_MARKER and row.get("optimizer_version") == OPTIMIZER_VERSION):
                return _public(row)
            row.update({"status": "GENERATING_RESUME", "error": None, "updated_at": _now()})
            _save(state)
            _ensure_master()
            actual_sha = _master_hash()
            saved_row = _state()["jobs"].get(key) or {}
            if saved_row.get("master_sha256") == actual_sha and saved_row.get("base_resume_parser_repaired"):
                row["master_sha256"] = actual_sha
        try:
            if not actual_sha:
                raise RuntimeError("Junior base resume could not be reconstructed from the saved source.")
            if actual_sha != row["master_sha256"]:
                backup = JUNIOR_DIR / "master_before_pdf_parser_repair.docx"
                # Keep existing pasted JDs usable after repairing the known v1
                # PDF conversion: migrate only if the submitted hash exactly
                # matches the archived original. Other base changes still fail.
                old_sha = (hashlib.sha256(backup.read_bytes()).hexdigest()
                           if backup.is_file() else None)
                if old_sha == row["master_sha256"]:
                    row["master_sha256"] = actual_sha
                    row["base_resume_parser_repaired"] = True
                    with LOCK:
                        current_state = _state()
                        if key in current_state["jobs"]:
                            current_state["jobs"][key]["master_sha256"] = actual_sha
                            current_state["jobs"][key]["base_resume_parser_repaired"] = True
                            _save(current_state)
                else:
                    raise RuntimeError("Junior master resume has changed and the JD must be refreshed.")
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
                "format_version": STYLE_MARKER if ready else None,
                "optimizer_version": OPTIMIZER_VERSION if ready else None,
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
    """Match Paste Job Description: resume interrupted jobs after redeploy."""
    _flag_outdated_format_results()
    keys = [key for key, row in _state()["jobs"].items()
            if row.get("status") in PROCESSING]
    if keys:
        threading.Thread(
            target=lambda: [process_description(key) for key in keys],
            daemon=True,
            name="junior-pasted-jd-recovery",
        ).start()


@router.get("/api/junior-jds/diagnostics")
def diagnostics():
    """Private, read-only diagnosis without leaking uploaded JD or API keys."""
    jobs = list(_state()["jobs"].values())
    failures = [
        {
            "key": row.get("key"),
            "title": row.get("title"),
            "status": row.get("status"),
            "error": row.get("error"),
            "generation_errors": row.get("generation_errors"),
            "updated_at": row.get("updated_at"),
            "quality_gates": (row.get("ats_audit") or {}).get("quality_gates"),
        }
        for row in sorted(jobs, key=lambda r: r.get("updated_at") or "", reverse=True)
        if row.get("status") not in PROCESSING | {"RESUME_READY"}
    ]
    return {
        "source": "private_saved_junior_base_resume",
        "master_present": bool(_master_hash()),
        "resume_api_key_present": bool(os.getenv("OPENAI_API_KEY") or os.getenv("RESUME_LLM_API_KEY")),
        "pdf_renderer_available": bool(_find_office()),
        "model_configured": bool(os.getenv("RESUME_LLM_MODEL")),
        "recent_failures": failures[:10],
        "job_count": len(jobs),
        "ready": sum(r.get("status") == "RESUME_READY" for r in jobs),
        "processing": sum(r.get("status") in PROCESSING for r in jobs),
        "error_count": len(failures),
    }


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
    _flag_outdated_format_results()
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
    _flag_outdated_format_results()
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
    media = ("application/pdf" if kind == "pdf" else
             "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    disposition = "inline" if kind == "pdf" else "attachment"
    return FileResponse(path, media_type=media, headers={
        "Content-Disposition": disposition + '; filename="' + path.name + '"'
    })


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
    .replace('<button id="refresh" type="button">Refresh</button>',
             '<button id="refresh" type="button">Refresh</button><a class="btn" target="_blank" href="/api/junior-jds/diagnostics">Check generation status</a>')
    .replace("Saved descriptions & resumes", "Saved junior descriptions & resumes")
    .replace('placeholder="e.g. Data Engineer on GCP with GenAI"',
             'placeholder="e.g. Junior Data Engineer — SQL and Python"')
)


# Add the measured ATS outcome to the junior-only card; the senior
# Paste Job Description layout and behavior stay unchanged.
PAGE = PAGE.replace(
    "     (r.error?'<div class=\"meta warn\">'+escapeHtml(r.error)+'</div>':'')+",
    """     (r.ats_audit && typeof r.ats_audit.internal_ats_score==='number'
        ?'<div class="meta">Estimated ATS '+r.ats_audit.internal_ats_score+
          '/100 · Target 95/100'+
          (r.ats_audit.target_reached?' · Target reached':' · Target not reached')+'</div>'
        :'')+
     (r.ats_audit && Array.isArray(r.ats_audit.remaining_gaps) && r.ats_audit.remaining_gaps.length
        ?'<div class="meta">JD gaps: '+escapeHtml(r.ats_audit.remaining_gaps.slice(0,5).join(', '))+'</div>'
        :'')+
     (r.error?'<div class="meta warn">'+escapeHtml(r.error)+'</div>':'')+"""
)


@router.get("/junior-data-engineer", response_class=HTMLResponse)
def page():
    return HTMLResponse(PAGE)
