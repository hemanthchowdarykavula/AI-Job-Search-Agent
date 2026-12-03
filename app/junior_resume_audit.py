"""Junior variant of the SAME JD / ATS / layout quality gates as pasted JDs.

Master source is the user's separate PDF-derived junior resume, not the
senior Fidelity/Cigna/Target template. Scores are transparent *estimates*,
not claims about an employer's proprietary ATS.
"""
from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

from docx import Document

from app.jd_coverage_plan import build_coverage_plan, _aliases
from app.junior_evidence_matrix import evidence_matrix

HEADINGS = ("PROFESSIONAL SUMMARY", "TECHNICAL SKILLS", "PROFESSIONAL EXPERIENCE", "EDUCATION")
METRIC_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:%|million|billion|[km]|years?|months?|TB|GB|records?|rows?|pipelines?)\b", re.I)


def _text(doc):
    return "\n".join(p.text for p in doc.paragraphs)


def _has_term(text, term):
    """Count valid lexical aliases, not just verbatim JD strings.

    PySpark can substantiate Spark and Apache Airflow is Airflow;
    Git by itself does not prove CI/CD pipeline automation.
    """
    aliases = tuple(dict.fromkeys((str(term).lower(),) + tuple(_aliases(str(term)))))
    return any(re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])",
                         text, re.I) for alias in aliases)


def audit_junior_resume(job, master_path, resume_path, *, pdf_page_count=None):
    source = Document(str(master_path))
    output = Document(str(resume_path))
    before = [p.text for p in source.paragraphs]
    after = [p.text for p in output.paragraphs]
    source_text = _text(source)
    result_text = _text(output)
    from app.junior_job_descriptions import _editable_paragraphs
    editable = {idx for idx, _ in _editable_paragraphs(source)}
    # Only the resume headline may be updated outside editable content.
    brandable = len(before) > 1 and before[1].strip().lower() in {"data engineer", "junior data engineer"}
    unchanged = all(
        a == b for idx, (a, b) in enumerate(zip(before, after))
        if idx not in editable and not (brandable and idx == 1)
    )
    chronology_preserved = len(before) == len(after) and unchanged
    heading_coverage = sum(
        any(p.strip().upper() == h for p in after) for h in HEADINGS
    ) / len(HEADINGS)
    # All experience/project bullets remain the same count and position.
    source_bullet_positions = [
        i for i, p in enumerate(source.paragraphs)
        if "list" in (p.style.name or "").lower() or p.text.lstrip().startswith(("•", "●"))
    ]
    result_bullet_positions = [
        i for i, p in enumerate(output.paragraphs)
        if "list" in (p.style.name or "").lower() or p.text.lstrip().startswith(("•", "●"))
    ]
    bullets_preserved = source_bullet_positions == result_bullet_positions
    extra_metrics = sorted(set(METRIC_RE.findall(result_text)) - set(METRIC_RE.findall(source_text)))
    # Unlike the senior writer, junior tailoring cannot introduce an
    # employer/tool specialization unless that tool appears in the actual
    # uploaded base. Matching the JD alone is not evidence of hands-on use.
    technology_labels = (
        "AWS Glue", "Amazon EMR", "Amazon S3", "Amazon Redshift", "Amazon Kinesis",
        "Azure Data Factory", "Azure Databricks", "Microsoft Fabric", "BigQuery",
        "Google Cloud", "GCP", "AlloyDB", "Snowflake", "Databricks", "Delta Lake",
        "Apache Kafka", "Apache Spark", "PySpark", "Terraform", "Docker",
        "Kubernetes", "FastAPI", "Airflow", "dbt", "Tableau", "Power BI",
        "Java", "Python", "SQL", "Scala", "React", "Looker",
    )
    unbacked_technology = [
        term for term in technology_labels
        if _has_term(result_text, term) and not _has_term(source_text, term)
    ]
    factual_pass = chronology_preserved and bullets_preserved and not extra_metrics and not unbacked_technology

    # Use the same deterministic JD coverage plan as the senior pipeline,
    # but distinguish source-supported requirements from unsupported ones.
    job_view = SimpleNamespace(description=str(job.get("description") or ""),
                               title=str(job.get("title") or "Junior Data Engineer"))
    original_skills = [p.strip() for p in before if ":" in p and len(p) < 300]
    plan = build_coverage_plan(job_view, {"skills": original_skills})
    required = list(dict.fromkeys(plan.get("must_cover_terms") or []))
    supported = [term for term in required if _has_term(source_text, term)]
    unsupported = [term for term in required if term not in supported]
    present = [term for term in supported if _has_term(result_text, term)]
    missing = [term for term in supported if term not in present]
    # Denominator includes *all* required JD terms, not merely those already
    # in the base resume. An unsupported skill is a real fit gap; it must lower
    # the estimate rather than being silently excluded to manufacture 95%.
    coverage = 100.0 * len(present) / len(required) if required else 0.0
    supported_coverage = 100.0 * len(present) / len(supported) if supported else 100.0
    # Even with flawless editing, evidence-limited JD coverage cannot exceed
    # this upper bound. Report it rather than claim 95 for missing experience.
    source_evidence_ceiling = round(
        0.65 * (100.0 * len(supported) / len(required) if required else 0.0)
        + 35.0
    )
    title = str(job.get("title") or "Junior Data Engineer")
    title_words = [w for w in re.findall(r"[A-Za-z]+", title) if w.lower() not in {"junior", "entry", "level", "i", "ii"}]
    title_alignment = 100 if all(re.search(r"\b" + re.escape(w) + r"\b", result_text, re.I) for w in title_words) else 65
    structure = round(heading_coverage * 100)
    readable = 100 if len(result_text.strip()) >= 400 and bullets_preserved else 70
    score = round(0.65 * coverage + 0.15 * structure + 0.10 * title_alignment + 0.10 * readable)
    pdf_valid = pdf_page_count is not None and 1 <= pdf_page_count <= 3
    gates = {
        "structure": structure == 100 and chronology_preserved and bullets_preserved,
        "metrics": not extra_metrics,
        "domain_coherence": chronology_preserved,
        "cloud_credibility": not unbacked_technology,
        "artifact_validation": pdf_valid,
    }
    # Exactly like the original pipeline, scoring is advisory; factual
    # integrity and file validation are hard gates.
    passable = all(gates.values())
    strict_95 = score >= 95 and not missing and not unsupported and passable
    evidence = evidence_matrix(str(job.get("description") or ""),
                               master_path, resume_path)
    return {
        "passed": passable,
        "strict_audit_passed": strict_95,
        "internal_ats_score": score,
        "target": 95,
        "source_evidence_ceiling_estimate": source_evidence_ceiling,
        "target_evidence_feasible": source_evidence_ceiling >= 95 and not unsupported,
        "compatibility_score": score,
        "recruiter_fit_score": score,
        "keyword_coverage": round(coverage),
        "source_supported_keyword_coverage": round(supported_coverage),
        "must_cover_experience_terms": required,
        "missing_jd_keywords": missing,
        "unsupported_jd_requirements": unsupported,
        "source_supported_requirements": supported,
        "experience_evidence": evidence,
        "supported_experience_underemphasized": evidence["supported_experience_underemphasized"],
        "experience_not_demonstrated_in_base": evidence["experience_not_demonstrated_in_base"],
        "quality_gates": gates,
        "blocking_quality_gates": [k for k, ok in gates.items() if not ok],
        "advisory_quality_gates": (["ats_target_95"] if not strict_95 else []),
        "quality_heuristics_are_advisory": True,
        "source_resume_preserved": chronology_preserved,
        "master_bullet_count_preserved": bullets_preserved,
        "unapproved_metric_claims": extra_metrics,
        "unsupported_new_technologies": unbacked_technology,
        "note": (
            "Internal ATS estimate, not an employer ATS result. 95 is the optimization "
            "goal, never a guaranteed hiring outcome. Missing JD skills not evidenced "
            "by the uploaded junior resume remain explicit gaps."
        ),
        "status": "ATS_PASS" if strict_95 else ("READY_WITH_DISCLOSED_GAPS" if passable else "HOLD_CONTENT_CORRECTNESS"),
    }
