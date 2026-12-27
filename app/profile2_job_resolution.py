"""Profile 2 exact-job URL resolution; never infer a different employer/ATS."""
import json
import os
import re
from urllib.parse import urlsplit, urljoin

VERSION = 4
LEGACY_REPAIR_VERSION = 3
OVERRIDES_VAR = "PROFILE2_VERIFIED_JOB_OVERRIDES_JSON"


def meta_job_id(url):
    p = urlsplit(url or "")
    if p.hostname not in {"www.metacareers.com", "metacareers.com"}:
        return None
    m = re.fullmatch(r"/(?:profile/)?(?:job_details|create_application|jobs)/(\d+)/?", p.path)
    return m.group(1) if m else None


def verified_override(url):
    job_id = meta_job_id(url)
    if not job_id:
        return None
    try:
        entry = json.loads(os.getenv(OVERRIDES_VAR, "{}")).get(job_id)
        if (isinstance(entry, dict) and entry.get("title") and entry.get("description")
                and meta_job_id(entry.get("application_url")) == job_id
                and "/create_application/" in entry["application_url"]):
            return entry
    except (TypeError, ValueError, AttributeError):
        pass
    return None


def resolve(url, manual):
    submitted = manual._normalize_url(url)
    job_id = meta_job_id(submitted)
    if job_id:
        detail = f"https://www.metacareers.com/profile/job_details/{job_id}/"
        apply = f"https://www.metacareers.com/profile/create_application/{job_id}/"
        override = verified_override(submitted)
        if override:
            title, desc = override["title"], override["description"]
            location = override.get("location", "")
            source = "browser_verified_exact_job"
        else:
            # Meta's portal is JS-rendered. Only read that exact official detail
            # page; never scan unrelated links for another ATS.
            try:
                page = manual._fetch_public_page(detail) or ""
            except Exception:
                page = ""
            meta = manual._jsonld_metadata(page)
            title = (meta.get("title") or manual._heading_job_title(page)
                     or manual._fallback_title_company(page)[0])
            desc = meta.get("description") or manual._best_resolved_description(page, "manual_link") or ""
            location = meta.get("location", "")
            source = "meta_official_detail"
        complete = bool(override or (manual._looks_like_complete_jd(desc, "manual_link")
                         and re.search(r"qualifications|requirements", desc, re.I)
                         and re.search(r"responsibilities|duties", desc, re.I)))
        usable = complete or manual._looks_like_usable_jd(desc, "manual_link")
        verified_title = manual._has_verified_job_title(title)
        return dict(external_id=manual._key_for_url(submitted), submitted_url=submitted,
                    url=apply, original_url=detail, application_url=apply, job_detail_url=detail,
                    source="meta_careers", ats_provider="meta_careers", ats_label="Meta Careers",
                    requisition_id=job_id, company="Meta", company_key="Meta", company_verified=True,
                    company_source=source, title=title if verified_title else "Job opening",
                    title_verified=verified_title, description=desc, location=location,
                    description_complete=complete, description_usable=bool(usable),
                    description_source=source, tailoring_mode="FULL_JD" if complete else "INCOMPLETE_JD",
                    manual_link=True, manual_filters_bypassed=True, application_route="MANUAL_LINK")
    raw = manual.fetch_manual_job(submitted)
    detail = raw.get("original_url") or raw.get("url") or submitted
    raw["job_detail_url"] = detail
    # The EU Greenhouse region uses the same identifiable board tenant as the
    # original US Greenhouse resolver. Trust it only for the exact official
    # tenant/job URL, not for an arbitrary provider or redirect.
    parsed = urlsplit(detail)
    if (raw.get("ats_provider") == "greenhouse_eu"
            and parsed.hostname == "job-boards.eu.greenhouse.io"
            and re.fullmatch(r"/[^/]+/jobs/\d+/?", parsed.path)
            and not raw.get("company_verified")):
        tenant = parsed.path.split("/")[1]
        label = manual._ats_company_hint("greenhouse", tenant, detail)
        if label:
            raw.update(company=label, company_key=label, company_verified=True,
                       company_source="ats_tenant", ats_label="Greenhouse",
                       ats_tenant=label)

    # Use the shared resolver's specific explicit application destination when
    # available, not a guessed career-home link or a third-party marketing URL.
    application = raw.get("application_url") or raw.get("apply_url")
    if application:
        try:
            application = manual._normalize_url(urljoin(detail, application))
            detail_ids = set(re.findall(r"[A-Za-z0-9_-]{6,}", urlsplit(detail).path.split("/")[-1] or urlsplit(detail).path.rstrip("/").split("/")[-1]))
            same_job = (application == detail or any(x in application for x in detail_ids)
                        or (raw.get("requisition_id") and str(raw["requisition_id"]) in application))
            if urlsplit(application).hostname == urlsplit(detail).hostname and same_job:
                raw["application_url"] = application
                raw["url"] = application
            else:
                raw.pop("application_url", None)
        except ValueError:
            raw.pop("application_url", None)
    return raw


def requeue_verified_repairs(manual):
    """One-time targeted repair of previously incomplete, unapplied records."""
    state = manual._load_state()
    changed = False
    for row in state["jobs"].values():
        if (row.get("application_status") == "SUBMITTED_CONFIRMED"
                or row.get("profile2_workflow_version", 0) >= LEGACY_REPAIR_VERSION
                or not verified_override(row.get("submitted_url"))):
            continue
        row.update(status="PENDING", next_action=None, description="",
                   description_complete=False, description_usable=False, error=None,
                   ignore_reason=None, pdf_path=None, resume_path=None, ats_audit=None,
                   artifact_validation=None, resume_source_label=None,
                   profile2_workflow_version=VERSION, updated_at=manual._now())
        changed = True
    if changed:
        manual._save_state(state)
        print("PROFILE2 verified-job repair queued", flush=True)


def requeue_score_optimization(manual):
    """One-time optimization of previously generated, unapplied below-target
    records. Reuse their complete verified JD and preserve prior PDFs/scores
    until a better validated result is available.
    """
    state = manual._load_state()
    changed = 0
    for row in state["jobs"].values():
        audit = row.get("ats_audit") or {}
        ats = audit.get("internal_ats_score")
        fit = audit.get("recruiter_fit_score")
        if (row.get("application_status") == "SUBMITTED_CONFIRMED"
                or row.get("status") != "READY_TO_APPLY"
                or row.get("profile2_workflow_version",0) >= VERSION
                or not row.get("description_complete") or not row.get("description")
                or (isinstance(ats,(int,float)) and isinstance(fit,(int,float)) and ats>=95 and fit>=95)):
            continue
        row.update(status="PENDING", next_action=None, error=None,
                   profile2_score_optimization=True, profile2_workflow_version=VERSION,
                   updated_at=manual._now())
        changed += 1
    if changed:
        manual._save_state(state)
        print(f"PROFILE2 score optimization queued | jobs={changed}",flush=True)
