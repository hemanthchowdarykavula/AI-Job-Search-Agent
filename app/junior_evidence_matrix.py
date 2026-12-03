"""Explain JD gaps against *evidenced* junior resume experience.

An item in Technical Skills is not treated as proof of project delivery. This
matrix is advisory, not an employer ATS score, and never manufactures history.
It is used as targeted feedback for truthful rewriting of supported concepts.
"""
from __future__ import annotations

import re
from docx import Document

# Requirement, JD trigger, evidence of applied experience (not mere skill tag).
# Patterns intentionally require an action/context for high-stakes assertions.
REQUIREMENTS = (
    ("cloud_etl", r"pipeline|etl|elt|data engineering",
     r"(?:develop|build|built|maintain|design|implement|support).{0,85}(?:etl|pipeline|pyspark|data processing)"),
    ("sql_transformations", r"\bsql\b|aggregat|transform",
     r"(?:sql|queries|window function|cte).{0,110}(?:transform|aggregat|join|report|validat|model)|(?:transform|aggregat|join).{0,110}(?:sql|queries)"),
    ("warehouse", r"warehous|snowflake|redshift",
     r"(?:develop|build|model|transform|maintain).{0,110}(?:snowflake|redshift|warehous)|(?:snowflake|redshift).{0,110}(?:transform|model|report)"),
    ("dimensional_modeling", r"kimball|dimensional|data model|business intelligence",
     r"(?:design|build|built|develop).{0,100}(?:star schema|dimensional|fact table)|(?:star schema|fact table).{0,100}(?:dimension|model)"),
    ("python_automation", r"python|automat",
     r"(?:automate|develop|build|create|wrote).{0,110}(?:python|script)|(?:python|script).{0,110}(?:automat|extract|transform)"),
    ("deployment_automation", r"ci/cd|deployment automat|devops|infrastructure.as.code",
     r"(?:automate|build|implement|maintain).{0,115}(?:ci/cd|jenkins pipeline|deployment|release pipeline|terraform)|(?:ci/cd|jenkins pipeline).{0,115}(?:automate|deploy|build)"),
    ("serverless_containers", r"serverless|container|docker|kubernetes|lambda|function.as.a.service|batch compute",
     r"(?:develop|build|deploy|operate|implement).{0,110}(?:lambda|docker|kubernetes|ecs|batch|cloud run)|(?:lambda|docker|kubernetes|ecs).{0,100}(?:deploy|container|runtime)"),
    ("orchestration", r"orchestrat|workflow",
     r"(?:develop|build|implement|maintain|orchestrat).{0,100}(?:airflow|workflow|step function)|(?:airflow|step function).{0,100}(?:dependenc|schedule|workflow)"),
    ("data_security_access", r"access management|rbac|role.based|audit|governance|security|compliance",
     r"(?:provision|implement|manage|review|audit|enforce).{0,110}(?:role.based|permission|iam|access control|security|governance|audit)"),
    ("rest_integrations", r"rest api|api gateway|web service|apis\b",
     r"(?:integrat|develop|build|consum|implement|call).{0,100}(?:rest api|api gateway|web service|http endpoint)|(?:rest api|web service).{0,100}(?:integrat|endpoint|request)"),
    ("monitoring_incidents", r"logging|monitoring|alerting|incident|troubleshoot",
     r"(?:monitor|troubleshoot|investigat|log|alert|root cause).{0,100}(?:pipeline|failure|incident|execution|workload|data)|(?:pipeline|workload).{0,100}(?:log|monitor|failure)"),
    ("product_collaboration", r"product owner|stakeholder|collaborat|communicat",
     r"(?:partner|collaborat|work).{0,100}(?:product owner|stakeholder|business user|non.technical)|(?:product owner|stakeholder).{0,100}(?:requirement|design)"),
    ("nosql_sources", r"nosql",
     r"(?:integrat|ingest|transform|query|develop).{0,100}(?:dynamodb|mongodb|cassandra|nosql)"),
    ("modeling_tools", r"sqldbm|database modeling tool",
     r"(?:design|model|develop).{0,100}(?:sqldbm|erwin|er/studio|dbdiagram)"),
    ("pii_tokenization", r"tokenized pii|tokenization",
     r"(?:tokeniz|mask|encrypt).{0,100}(?:pii|personal data|sensitive data)"),
    ("insurance", r"insurance industry|insurance experience",
     r"(?:insurance|claims|underwriting|policyholder|actuarial)"),
)


def _matches(pattern, value):
    # A proof claim must appear within one actual bullet/paragraph, rather
    # than accidentally joining two unrelated lines into fake experience.
    return bool(re.search(pattern, value, re.I))


def _experience_and_projects(doc):
    """Read prose/bullets for project delivery, excluding skills/headline."""
    section = ""
    proof = []
    for p in doc.paragraphs:
        val = p.text.strip()
        upper = val.upper()
        if upper in {"PROFESSIONAL SUMMARY", "TECHNICAL SKILLS",
                     "PROFESSIONAL EXPERIENCE", "PROJECTS", "EDUCATION",
                     "PUBLICATIONS", "CERTIFICATIONS"}:
            section = upper
            continue
        if section in {"PROFESSIONAL EXPERIENCE", "PROJECTS"} and val:
            # Exclude generic Technologies rows and employer/job-title labels.
            if not val.startswith(("Technologies:", "Environment:")):
                proof.append(val)
    return "\n".join(proof)


def evidence_matrix(job_description, source_path, output_path):
    """Classify relevant requirement evidence and surface truthful rewriting targets."""
    source = Document(str(source_path))
    output = Document(str(output_path))
    source_proof = _experience_and_projects(source)
    output_proof = _experience_and_projects(output)
    source_all = "\n".join(p.text for p in source.paragraphs)
    output_all = "\n".join(p.text for p in output.paragraphs)

    items = []
    for name, trigger, experience in REQUIREMENTS:
        if not _matches(trigger, job_description or ""):
            continue
        src_demonstrated = _matches(experience, source_proof)
        out_demonstrated = _matches(experience, output_proof)
        # Keywords in a skills line are not evidence of hands-on execution.
        source_listed = _matches(experience, source_all)
        output_listed = _matches(experience, output_all)
        source_status = ("demonstrated" if src_demonstrated else
                         "mentioned" if source_listed else "not_demonstrated")
        output_status = ("demonstrated" if out_demonstrated else
                         "mentioned" if output_listed else "not_demonstrated")
        items.append({
            "requirement": name,
            "source_status": source_status,
            "tailored_status": output_status,
            "can_emphasize_from_source": src_demonstrated,
            "needs_better_emphasis": src_demonstrated and not out_demonstrated,
        })

    supported_gaps = [x["requirement"] for x in items if x["needs_better_emphasis"]]
    missing_experience = [x["requirement"] for x in items
                          if x["source_status"] == "not_demonstrated"]
    return {
        "requirements": items,
        "supported_experience_underemphasized": supported_gaps,
        "experience_not_demonstrated_in_base": missing_experience,
        "evidenced_requirement_count": sum(x["source_status"] == "demonstrated" for x in items),
        "requirement_count": len(items),
    }
