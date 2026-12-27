"""Authenticated second-profile copy of path 2, using the shared manual queue."""
from __future__ import annotations

import html

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import HTMLResponse

from app import manual_job_links as manual
from app.pasted_job_descriptions import _authenticate
from app.profile2_resume import load_base

router = APIRouter(prefix="/profile-2", dependencies=[Depends(_authenticate)])

@router.on_event("startup")
def recover():
    # Existing Hemanth reset/recovery environment switches must NEVER reset
    # the second profile. Recover its unfinished batches independently.
    try:
        load_base()
    except RuntimeError:
        return
    manual.as_profile2(manual._recover_interrupted_jobs)

@router.get("/manual-links", response_class=HTMLResponse)
def page():
    try:
        name = html.escape(load_base()["name"])
    except RuntimeError:
        raise HTTPException(503, "Profile 2 base resume is not configured.") from None
    # Reuse the exact established manual-link UI and actions. Only path and
    # profile identity differ, plus transparent measured matching scores.
    source = manual.MANUAL_PAGE
    source = source.replace("/api/manual-links", "/profile-2/api/manual-links")
    source = source.replace('<a class="active" href="/manual-links">', '<a href="/manual-links">')
    source = source.replace('<a href="/profile-2/manual-links">🔗 <span>Profile 2 · Manual Job Links</span></a>',
                            '<a class="active" href="/profile-2/manual-links">🔗 <span>'+name+' · Manual Job Links</span></a>')
    source = source.replace("Job Discovery</span>", "Profile 1 · Job Discovery</span>").replace("<span>Manual Job Links</span>", "<span>Profile 1 · Manual Links</span>").replace("<span>Paste Job Description</span>", "<span>Profile 1 · Paste JD</span>")
    source = source.replace("<h1>Manual Job Links</h1>", "<h1>"+name+" · Manual Job Links</h1>")
    source = source.replace("uses the same production resume pipeline as Job Discovery.",
                            "generates a resume using this profile’s uploaded base and the verified job description.")
    source = source.replace("No discovery filters · Same resume rules", "Profile 2 only · 95% ATS and job-fit target")
    source = source.replace("ATS resolution, JD quality gates, resume tailoring, validation, and formatting remain shared with production.",
                            "ATS/JD verification is shared. Resume content, formatting, records and files are isolated to this profile. ATS and fit scores are internal estimates, not vendor results. Low scores and missing terms are advisory, as in the original workflow.")
    source = source.replace("let meta=[ats(r),", "let audit=r.ats_audit||{};let score=audit.internal_ats_score;let meta=[ats(r),")
    source = source.replace("Updated '+esc(nice(r.updated_at))+'</span>", """Updated '+esc(nice(r.updated_at))+'</span>'+(score!=null?'<span>ATS '+esc(score)+'% · Fit '+esc(audit.recruiter_fit_score??'—')+'% · JD coverage '+esc(audit.keyword_coverage??'—')+'%</span>':'')+(audit.missing_jd_keywords?.length?'<span>Missing: '+esc(audit.missing_jd_keywords.join(', '))+'</span>':'')+'""")
    return HTMLResponse(source, headers={"Cache-Control":"no-store"})

@router.get("/api/manual-links")
def listing():
    return manual.as_profile2(manual.api_list)

@router.post("/api/manual-links")
def add(body: manual.LinksInput, background_tasks: BackgroundTasks):
    try:
        load_base()
    except RuntimeError:
        raise HTTPException(503,"Profile 2 base resume is not configured.") from None
    return manual.as_profile2(manual.api_add,body,background_tasks)

@router.post("/api/manual-links/{key:path}/process")
def process(key: str, force_refetch: bool=False):
    return manual.as_profile2(manual.api_process,key,force_refetch)

@router.post("/api/manual-links/{key:path}/retry")
def retry(key: str, background_tasks: BackgroundTasks):
    return manual.as_profile2(manual.api_retry,key,background_tasks)

@router.patch("/api/manual-links/{key:path}")
def edit(key: str, body: manual.ManualEdit):
    return manual.as_profile2(manual.api_edit,key,body)

@router.delete("/api/manual-links/{key:path}")
def delete(key: str):
    return manual.as_profile2(manual.api_delete,key)

@router.post("/api/manual-links/{key:path}/confirm-submitted")
def confirm(key: str):
    return manual.as_profile2(manual.api_confirm,key)

@router.get("/manual-resume/{key:path}")
def resume(key: str):
    result=manual.as_profile2(manual.manual_resume,key)
    result.headers["Cache-Control"]="no-store"
    return result
