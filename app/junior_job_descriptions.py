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
    profile_sha = _master_hash()
    payload = [company.lower(), title.lower(), description, profile_sha]
    digest = hashlib.sha256(json.dumps(payload).encode("utf-8")).hexdigest()[:24]
    key = "junior-jd-" + digest
    with LOCK:
        state = _state()
        if key in state["jobs"]:
            return _public(state["jobs"][key])
        row = {"key": key, "company": company, "title": title,
               "description": description, "url": data.url.strip(),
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
            master_blob = MASTER_PATH.read_bytes() if MASTER_PATH.exists() else b""
            actual_sha = hashlib.sha256(master_blob).hexdigest() if master_blob else ""
        try:
            if not master_blob or actual_sha != row["master_sha256"]:
                raise RuntimeError("Junior master resume has changed. Submit the job description again with the current resume.")
            docx, pdf, count, pages = _make_resume(row, master_blob)
            row.update({"status": "RESUME_READY", "next_action": "READY_TO_REVIEW",
                        "resume_path": docx, "pdf_path": pdf,
                        "edit_count": count, "page_count": pages, "error": None})
        except Exception as exc:
            row.update({"status": "HOLD_RESUME_ERROR", "next_action": "HOLD_RESUME_ERROR",
                        "error": str(exc)})
        row["updated_at"] = _now()
        with LOCK:
            state = _state()
            if key in state["jobs"]:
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
    return {"jobs": rows}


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


PAGE = r'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Junior Data Engineer · Resume Tailoring</title>
<style>
:root{--bg:#07111f;--panel:#0b1726;--line:#21344a;--muted:#91a4bc;--text:#edf3fb}
*{box-sizing:border-box}body{margin:0;background:var(--bg);font:14px Segoe UI,Arial,sans-serif;color:var(--text)}
.app{display:grid;grid-template-columns:220px minmax(0,1fr);min-height:100vh}
aside{background:#0a1625;border-right:1px solid var(--line);padding:22px 14px}
.brand{font-size:20px;font-weight:850;padding:0 8px 24px}
nav{display:grid;gap:6px}nav a{color:#c7d2e2;text-decoration:none;padding:11px 12px;border-radius:8px;font-weight:650}
nav a.active,nav a:hover{background:#173967;color:white}
main{padding:26px clamp(16px,3vw,40px);width:100%;max-width:1120px;margin:auto}
h1{font-size:27px;margin:0 0 10px}.muted{color:var(--muted);line-height:1.6}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:18px;margin-top:20px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}
label{display:block;font-size:12px;font-weight:750;color:#c3d3e8;margin:8px 0}
input,textarea{font:inherit;background:#071321;color:white;border:1px solid #2a4058;border-radius:8px;padding:11px 12px;width:100%}
textarea{min-height:240px;resize:vertical}
button,.btn{font:inherit;border:1px solid #30465f;background:#13253a;color:#dce7f5;padding:10px 12px;border-radius:7px;cursor:pointer;text-decoration:none;display:inline-block;margin:6px 5px 6px 0}
button.primary{background:#2f73df;border-color:#4388f4;color:white;font-weight:750}
.note{font-size:12px;color:#a9b8ca}.item{border-top:1px solid #21344a;padding:14px 0}
.item strong{display:block;margin-bottom:6px}.ready{color:#66deb0}.warn{color:#f2ba7b}
@media(max-width:820px){.app{display:block}aside{padding:12px}nav{display:flex;overflow-x:auto;white-space:nowrap}.grid{grid-template-columns:1fr}main{padding:18px}}
</style></head><body><div class="app"><aside><div class="brand">💼 Auto Apply</div>
<nav><a href="/">⌂ Job Discovery</a><a href="/manual-links">🔗 Manual Job Links</a>
<a href="/pasted-jds">📝 Paste Job Description</a>
<a class="active" href="/junior-data-engineer">🎓 Junior Data Engineer</a></nav></aside>
<main><h1>Junior Data Engineer — Resume Tailoring</h1>
<p class="muted">A separate fourth path for junior and entry-level roles. Your previously supplied Data Engineer PDF is already saved as the default junior base resume. Just paste each job description. We keep your actual employers, dates, education and technologies tied to your uploaded resume. Generated documents are drafts for your review; pasted jobs are not independently verified open positions.</p>
<section class="panel"><h3>1. Your saved Junior Data Engineer base resume</h3>
<p class="note" id="profileStatus">Loading saved base resume…</p>
<p class="note">Source: Hemanth_Chowdary_Kavula_Data_Engineer_Resume.pdf (December 3, 2026). No upload is necessary. This junior profile does not replace your senior master resume.</p></section>
<section class="panel"><h3>2. Paste Junior Data Engineer job description</h3>
<form id="form"><div class="grid"><div><label for="title">Job title</label>
<input id="title" maxlength="180" value="Junior Data Engineer"></div>
<div><label for="company">Company (optional)</label>
<input id="company" maxlength="180" placeholder="Employer name"></div></div>
<label for="url">Application URL (optional)</label><input id="url" maxlength="2000" placeholder="https://...">
<label for="description">Complete job description</label>
<textarea id="description" minlength="60" maxlength="50000" required placeholder="Paste job responsibilities and requirements here..."></textarea>
<button class="primary" id="generate" type="submit">Generate Junior Resume</button>
<button id="refresh" type="button">Refresh</button><span class="note" id="message"></span></form></section>
<section class="panel"><h3>3. Junior resumes</h3><div id="jobs" class="note">Loading…</div></section>
</main></div><script>
const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function profile(){let r=await fetch('/api/junior-jds/profile',{cache:'no-store'});let d=await r.json();
$('profileStatus').textContent=d.configured?'Base resume saved and ready — just paste a job description.':'Default base resume unavailable; contact support.';return d.configured}
async function refresh(){try{let r=await fetch('/api/junior-jds',{cache:'no-store'});if(!r.ok)throw Error('Unable to load junior resumes');
let d=await r.json();$('jobs').innerHTML=(d.jobs||[]).map(x=>'<div class="item"><strong>'+esc(x.title)+'</strong>'+
'<div class="note">'+esc(x.company)+' · '+esc(x.status)+'</div>'+
(x.error?'<p class="warn">'+esc(x.error)+'</p>':'')+
(x.resume_url?'<a class="btn" target="_blank" href="'+esc(x.resume_url)+'">View PDF</a>':'')+
(x.docx_url?'<a class="btn" href="'+esc(x.docx_url)+'">Download Word</a>':'')+
(x.status==='HOLD_RESUME_ERROR'?'<button data-retry="'+esc(x.key)+'">Retry</button>':'')+
'<button data-delete="'+esc(x.key)+'">Delete</button></div>').join('')||'No junior descriptions added yet.';
}catch(e){$('message').textContent=e.message}}
$('form').onsubmit=async e=>{e.preventDefault();$('generate').disabled=true;try{let r=await fetch('/api/junior-jds',{method:'POST',headers:{'Content-Type':'application/json'},
body:JSON.stringify({description:$('description').value,title:$('title').value,company:$('company').value,url:$('url').value})});
let d=await r.json();if(!r.ok)throw Error(d.detail||'Could not start generation');
$('description').value='';$('message').textContent='Junior resume queued. Refresh to see results.';await refresh()}catch(e){$('message').textContent=e.message}finally{$('generate').disabled=false}};
$('jobs').onclick=async e=>{let b=e.target.closest('button');if(!b)return;let key=b.dataset.retry||b.dataset.delete;let action=b.dataset.retry?'retry':'delete';if(action==='delete'&&!confirm('Delete this junior resume draft?'))return;
b.disabled=true;try{let r=await fetch('/api/junior-jds/'+encodeURIComponent(key)+(action==='retry'?'/retry':''),{method:action==='retry'?'POST':'DELETE'});
if(!r.ok)throw Error('Action failed');await refresh()}catch(e){alert(e.message);b.disabled=false}};
$('refresh').onclick=refresh;profile();refresh();setInterval(refresh,12000);
</script></body></html>'''


@router.get("/junior-data-engineer", response_class=HTMLResponse)
def page():
    return HTMLResponse(PAGE)
