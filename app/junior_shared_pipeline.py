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
            for attempts in range(1, MAX_RESUME_ATTEMPTS + 1):
                try:
                    docx, pdf, edit_count, pages = junior._make_resume(
                        {"key": raw["external_id"], "company": raw["company"],
                         "title": raw["title"], "description": raw["description"]},
                        master.read_bytes())
                    audit = audit_junior_resume(raw, master, docx, pdf_page_count=pages)
                    artifact_validation = {
                        "passed": bool(audit.get("quality_gates", {}).get("artifact_validation")),
                        "page_count": pages,
                        "renderer": "libreoffice_headless",
                        "format_source": "user_supplied_junior_master",
                        "source_resume_format_preserved": bool(audit.get("source_resume_preserved")),
                    }
                    resume_path, pdf_path = docx, pdf
                    if audit["passed"]:
                        next_action = "READY_TO_APPLY"
                        break
                    errors.append("Content or format validation failed")
                except Exception as exc:
                    errors.append(str(exc))
                    if attempts >= MAX_RESUME_ATTEMPTS:
                        raise
            else:
                next_action = "HOLD_ARTIFACT_VALIDATION"
            if not audit.get("passed"):
                next_action = "HOLD_CONTENT_CORRECTNESS"
                # Do not publish a resume that failed factual or layout gates.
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
