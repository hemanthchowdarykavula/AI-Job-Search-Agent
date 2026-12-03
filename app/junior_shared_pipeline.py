"""Junior implementation behind the SAME shared manual/pasted-JD orchestration.

The workflow still enters as FINAL_JD_VERIFIED, prepares one JD-specific
resume, validates content and PDF, and returns the standard manifest schema.
Only the source resume, junior-specific factual contracts, and renderer differ.
"""
from __future__ import annotations

import json
from pathlib import Path

from app.junior_resume_audit import audit_junior_resume

MAX_RESUME_ATTEMPTS = 2


def prepare(report_path, output_path="generated/application_manifest.json",
            *, external_id=None, limit=None):
    from app import junior_job_descriptions as junior

    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    manifest = []
    for item in report.get("results", []):
        if item.get("action") != "FINAL_JD_VERIFIED":
            continue
        raw = item["job"]
        if raw.get("resume_profile") != "junior_data_engineer":
            raise RuntimeError("Junior generator received an unrelated resume profile")
        if external_id is not None and raw.get("external_id") != external_id:
            continue
        if limit is not None and len(manifest) >= limit:
            break
        junior._ensure_master()
        master = junior.MASTER_PATH
        audit = {}
        artifact_validation = {"passed": False, "reason": "Not yet validated"}
        resume_path = pdf_path = None
        attempts = 0
        next_action = "HOLD_RESUME_ERROR"
        errors = []
        try:
            if not master.is_file():
                raise RuntimeError("Saved junior master resume is unavailable")
            if raw.get("master_sha256") != junior._master_hash():
                raise RuntimeError("Junior master changed; the JD must be regenerated against the current saved base.")
            # Optimize toward 95 with measured, source-supported gaps only.
            # Do not retry just because the JD requires experience the user
            # doesn't have; such gaps must be shown honestly in the audit.
            best_score = -1
            best_data = None
            best_audit = None
            feedback = None
            progress = []
            for attempts in range(1, MAX_RESUME_ATTEMPTS + 1):
                try:
                    job = {"key": raw["external_id"], "company": raw["company"],
                           "title": raw["title"], "description": raw["description"]}
                    if feedback:
                        docx, pdf, edit_count, pages = junior._make_resume(
                            job, master.read_bytes(), feedback=feedback)
                    else:
                        docx, pdf, edit_count, pages = junior._make_resume(
                            job, master.read_bytes())
                    candidate = audit_junior_resume(raw, master, docx,
                                                    pdf_page_count=pages)
                    progress.append({
                        "attempt": attempts,
                        "score": candidate.get("internal_ats_score"),
                        "source_supported_missing": candidate.get("missing_jd_keywords", []),
                        "source_experience_underemphasized": candidate.get("supported_experience_underemphasized", []),
                        "unsupported_jd_requirements": candidate.get("unsupported_jd_requirements", []),
                    })
                    if not candidate.get("passed"):
                        errors.append("Attempt " + str(attempts) +
                                      ": factual, layout or PDF gate failed")
                        continue
                    score = int(candidate.get("internal_ats_score") or 0)
                    if score > best_score:
                        best_score = score
                        best_audit = candidate
                        best_data = (Path(docx).read_bytes(), Path(pdf).read_bytes(),
                                     str(docx), str(pdf), pages)
                    if candidate.get("strict_audit_passed"):
                        break
                    # The next draft can only recover evidenced requirements
                    # not visible in the latest output, never unsupported work.
                    missing = candidate.get("missing_jd_keywords") or []
                    underemphasized = candidate.get("supported_experience_underemphasized") or []
                    if not missing and not underemphasized:
                        break
                    if feedback and score <= (progress[-2].get("score") or 0):
                        break
                    feedback = {
                        "missing_source_supported_terms": missing,
                        "underemphasized_source_demonstrated_experience": underemphasized,
                        "source_supported_terms": candidate.get("source_supported_requirements") or [],
                        "unsupported_requirements_do_not_claim": candidate.get("unsupported_jd_requirements") or [],
                        "experience_not_demonstrated_do_not_claim": candidate.get("experience_not_demonstrated_in_base") or [],
                        "previous_internal_score": score,
                        "rewrite_goal": (
                            "Express source-demonstrated JD responsibilities using accurate "
                            "experience bullets and summary. Never convert a skill listing "
                            "or a job-description requirement into invented hands-on delivery."
                        ),
                    }
                except Exception as exc:
                    errors.append("Attempt " + str(attempts) + ": " + str(exc))
                    # API faults are worth retrying; malformed output or
                    # factual violations cannot be disguised with an ATS score.
                    if attempts >= MAX_RESUME_ATTEMPTS:
                        break
            if best_data:
                docx_bytes, pdf_bytes, docx, pdf, pages = best_data
                Path(docx).write_bytes(docx_bytes)
                Path(pdf).write_bytes(pdf_bytes)
                audit = best_audit
                audit["optimization_history"] = progress
                audit["optimization_passes"] = attempts
                audit["target_reached"] = bool(audit.get("strict_audit_passed"))
                audit["remaining_gaps"] = list(dict.fromkeys(
                    (audit.get("unsupported_jd_requirements") or [])
                    + (audit.get("missing_jd_keywords") or [])
                    + (audit.get("experience_not_demonstrated_in_base") or [])
                    + (audit.get("supported_experience_underemphasized") or [])
                ))
                audit["actionable_guidance"] = (
                    "Target 95 achieved by internal scoring; independently verify application eligibility."
                    if audit["target_reached"]
                    else "95 not achieved. Review the disclosed gaps; add only actual experience to the base resume."
                )
                artifact_validation = {
                    "passed": bool(audit.get("quality_gates", {}).get("artifact_validation")),
                    "page_count": pages,
                    "renderer": "libreoffice_headless",
                    "format_source": "user_supplied_junior_master",
                    "source_resume_format_preserved": bool(audit.get("source_resume_preserved")),
                }
                resume_path, pdf_path = docx, pdf
                next_action = "READY_TO_APPLY"
            else:
                next_action = "HOLD_RESUME_ERROR" if errors else "HOLD_CONTENT_CORRECTNESS"
                audit = audit or {
                    "passed": False, "error": "; ".join(errors) or "No safe output",
                    "internal_ats_score": None, "target": 95
                }
                resume_path = pdf_path = None
        except Exception as exc:
            next_action = "RETRY_RESUME_GENERATION" if any(
                term in str(exc).lower() for term in
                ("timeout", "429", "rate limit", "503", "temporarily unavailable")
            ) else "HOLD_RESUME_ERROR"
            # Do not hide the real error behind a generic HOLD. Users need
            # to distinguish API, PDF-rendering and template failures.
            audit = dict(audit or {})
            audit.update({
                "passed": False, "error": str(exc),
                "internal_ats_score": audit.get("internal_ats_score"),
                "target": 95,
            })
            resume_path = pdf_path = None

        record = {
            "external_id": raw["external_id"],
            "company": raw.get("company"),
            "title": raw.get("title"),
            "next_action": next_action,
            "resume_path": resume_path,
            "pdf_path": pdf_path,
            "ats_audit": audit,
            "artifact_validation": artifact_validation,
            "resume_tailoring_policy": {
                "mode": "FULL_JD",
                "source_master": "junior_data_engineer",
                "same_pipeline_stages_as_pasted_jd": True,
                "strict_95_target": 95,
                "strict_95_achieved": bool(audit.get("strict_audit_passed")),
                "score_is_estimate": True,
                "new_technology_requires_master_evidence": True,
            },
            "generation_attempts": attempts,
            "generation_errors": errors,
            "application_route": "PASTED_JD",
        }
        manifest.append(record)
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
