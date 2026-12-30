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
    from app.profile2_job_resolution import requeue_verified_repairs, requeue_score_optimization
    manual.as_profile2(requeue_verified_repairs, manual)
    manual.as_profile2(requeue_score_optimization, manual)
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
                            "ATS/JD verification is shared. Resume content, formatting, records and files are isolated to this profile. ATS and fit scores are internal estimates, not vendor results. Uses the same production job preparation, generation policy, LLM writer, and scoring as Profile 1, with this profile’s own master and PDF renderer. The generator reviews up to three drafts against both 95% targets; below-target scores stay visible.")
    source = source.replace("let meta=[ats(r),", "let audit=r.ats_audit||{};let score=audit.internal_ats_score;let meta=[ats(r),")
    source = source.replace("Updated '+esc(nice(r.updated_at))+'</span>", """Updated '+esc(nice(r.updated_at))+'</span>'+(score!=null?'<span>ATS '+esc(score)+'% · Fit '+esc(audit.recruiter_fit_score??'—')+'% · JD coverage '+esc(audit.keyword_coverage??'—')+'%</span><span class="score-target">'+(audit.both_targets_met?'95% targets met':'Below 95% target')+(audit.generation_attempts?' · '+esc(audit.generation_attempts)+' draft attempt(s)':'')+'</span>':'')+(audit.missing_jd_keywords?.length?'<span>Missing: '+esc(audit.missing_jd_keywords.join(', '))+'</span>':'')+(audit.needs_verified_experience?.length?'<span>Experience to verify: '+esc(audit.needs_verified_experience.join(', '))+'</span>':'')+'""")
    # Distinguish an application form from a posting when the latter is the
    # only destination available. A retry cannot silently substitute the base.
    source = source.replace('rel="noopener">Open Job</a>', 'rel="noopener">\'+(r.application_url?"Open Application":"Open Job Posting")+\'</a>')
    source = source.replace("""href="'+esc(r.url)+'" """.rstrip(), """href="'+esc(r.application_url||r.job_detail_url||r.url)+'" """.rstrip())
    source = source.replace('<div class="menu"><button class="btn deleteBtn"', '<div class="menu">\'+(!applied?\'<button class="btn" data-retry="\'+esc(r.key)+\'">Optimize Resume</button>\':\'\')+(r.job_detail_url?\'<a class="btn" target="_blank" rel="noopener" href="\'+esc(r.job_detail_url)+\'">View Job Posting</a>\':\'\')+\'<button class="btn deleteBtn"')
    source = source.replace("""<button class="btn primary" data-retry="'+esc(r.key)+'">↻ Retry</button>""", '<button class="btn primary" data-retry="\'+esc(r.key)+\'">↻ Retry</button>\'+(r.company_verified&&r.title_verified&&!r.description_complete?\'<button class="btn" data-paste-jd="\'+esc(r.key)+\'">Paste Full JD</button>\':\'\')+\'')
    source = source.replace('  let retry=e.target.closest("[data-retry]");', """  let paste=e.target.closest("[data-paste-jd]");
  if(paste){
    let description=prompt("Paste the complete job description from this exact job, including responsibilities and qualifications.");
    if(description&&description.trim()){
      try{
        let response=await fetch("/profile-2/api/manual-links/"+encodeURIComponent(paste.dataset.pasteJd)+"/full-jd",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({description})});
        let payload=await response.json();if(!response.ok)throw new Error(payload.detail||"Could not queue resume");
        await load();
      }catch(err){alert(err.message)}
    }
    return;
  }
  let retry=e.target.closest("[data-retry]");""")
    source = source.replace("</style>", """<style-placeholder></style>""".replace("<style-placeholder>", """
.actions>a.btn{white-space:normal;text-align:center;line-height:1.15}
.menu .btn{display:flex;width:100%;min-width:130px;white-space:nowrap;margin:2px 0}
.attentionRow .actions{display:flex;flex-wrap:wrap;justify-content:flex-end}
.attentionRow .actions .btn{width:auto;min-width:74px}
"""))
    return HTMLResponse(source, headers={"Cache-Control":"no-store"})

@router.get("/api/manual-links")
def listing():
    return manual.as_profile2(manual.api_list)

@router.get("/api/manual-links/declared-skills")
def declared_skills():
    return manual.as_profile2(manual.api_declared_skills)

@router.post("/api/manual-links/declared-skills")
def save_declared_skills(body: manual.DeclaredSkillInput):
    return manual.as_profile2(manual.api_save_declared_skills,body)

@router.post("/api/manual-links/declared-skills/remove")
def remove_declared_skill(body: manual.RemoveDeclaredSkillInput):
    return manual.as_profile2(manual.api_remove_declared_skill,body)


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
    def queue():
        state,row=manual._get(key)
        if (row.get("status")=="READY_TO_APPLY" and row.get("description_complete")
                and row.get("description") and row.get("application_status")!="SUBMITTED_CONFIRMED"):
            from app.profile2_job_resolution import VERSION
            row.update(status="PENDING",next_action=None,error=None,
                       profile2_score_optimization=True,profile2_workflow_version=VERSION,updated_at=manual._now())
            state["jobs"][key]=row
            manual._save_state(state)
            background_tasks.add_task(manual.as_profile2,manual.process_jobs,[key])
            return {"ok":True,"job":manual._public(row),"queued":True}
        return manual.api_retry(key,background_tasks)
    return manual.as_profile2(queue)

@router.post("/api/manual-links/{key:path}/full-jd")
def full_jd(key: str, body: manual.ManualEdit, background_tasks: BackgroundTasks):
    def queue():
        state, row = manual._get(key)
        if row.get("application_status") == "SUBMITTED_CONFIRMED" or manual._is_processing(row):
            raise HTTPException(409, "This job is already applied or processing.")
        if not row.get("company_verified") or not row.get("title_verified"):
            raise HTTPException(400, "Verify the exact job title and company before supplying its JD.")
        description = (body.description or "").strip()
        if not manual._looks_like_complete_jd(description, "manual_link"):
            raise HTTPException(400, "Please paste the complete posting, including duties and qualifications.")
        updated = manual.edit_job(key, manual.ManualEdit(description=description))
        background_tasks.add_task(manual.as_profile2, manual.process_jobs, [key])
        return {"ok": True, "job": updated, "queued": True}
    return manual.as_profile2(queue)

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

