"""Materialize the user-supplied junior base resume from its archived PDF text.

This is the Dec 3, 2026 two-page Hemanth_Chowdary_Kavula_Data_Engineer_Resume.pdf
uploaded in the conversation. The extracted source text is kept in a private
Railway environment setting, never published in the public GitHub repository.
"""
from __future__ import annotations

import io
import os
import re
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor
from app.junior_format import apply_junior_format

SEED_TEXT_PATH = Path(__file__).resolve().parents[1] / "data" / "junior_base_resume.txt"
HEADINGS = {"PROFESSIONAL SUMMARY", "TECHNICAL SKILLS", "PROFESSIONAL EXPERIENCE",
            "PROJECTS", "EDUCATION", "PUBLICATIONS", "CERTIFICATIONS"}
SKILL_PREFIXES = ("Programming Languages:", "Cloud Platforms:", "Big Data & Streaming:",
    "Databases & Data Warehousing:", "Data Integration & Orchestration:",
    "Data Modeling & Quality:", "DevOps & Analytics:", "Python Data Libraries:",
    "Technologies:")


EXPERIENCE_HEADINGS = (
    "Fidelity Investments |", "Mastercard |", "Arshil Digital Private Limited |",
)
ROLE_HEADINGS = ("Data Engineer", "Data Engineer Intern", "Junior Developer Intern")
PROJECT_HEADINGS = (" | GitHub", " | Live Site")


def _is_structural_line(value):
    return (
        value in HEADINGS
        or value.startswith(EXPERIENCE_HEADINGS)
        or value in ROLE_HEADINGS
        or any(label in value for label in PROJECT_HEADINGS)
        or value.startswith(SKILL_PREFIXES)
        or value.startswith("•")
        or value.startswith(("Master of Science", "Bachelor of Technology"))
        or value.startswith(("Rowan University", "RVR & JC College"))
    )


def _logical_lines(text):
    """Reassemble wrapped PDF text WITHOUT merging company/project headings.

    A prior version treated every line following a bullet as a continuation,
    swallowing Mastercard, Arshil Digital and some project headings. Preserve
    these boundaries before any junior AI tailoring occurs.
    """
    raw = [x.strip() for x in text.splitlines()]
    result = []
    for value in raw:
        if not value or value.startswith("<PARSED TEXT"):
            continue
        if not result or _is_structural_line(value):
            result.append(value)
            continue
        previous = result[-1]
        if previous.startswith("•"):
            result[-1] = previous + " " + value
        elif previous.startswith(SKILL_PREFIXES):
            result[-1] = previous + " " + value
        elif (previous.startswith("Data Engineer with hands-on") or
              (len(previous) > 95 and not previous.endswith("."))) and (
                  len(value) > 20 and "|" not in value):
            result[-1] = previous + " " + value
        else:
            result.append(value)
    return result


def from_pdf_text(text: str) -> bytes:
    """Create an editable, two-page-style Word baseline preserving all PDF facts.

    As with any PDF-to-Word reconstruction, line geometry is approximate; the
    archived source text is authoritative and the output is never the senior
    document.
    """
    if "Hemanth Chowdary Kavula" not in text or "Fidelity Investments" not in text:
        raise ValueError("Unexpected junior baseline content")
    lines = _logical_lines(text)
    doc = Document()
    section = doc.sections[0]
    section.top_margin = Inches(.58)
    section.bottom_margin = Inches(.58)
    section.left_margin = Inches(.65)
    section.right_margin = Inches(.65)
    styles = doc.styles
    normal = styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(9)
    normal.paragraph_format.space_after = Pt(2)
    normal.paragraph_format.line_spacing = 1.0
    current_section = ""
    for n, value in enumerate(lines):
        if value in HEADINGS:
            current_section = value
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(7)
            p.paragraph_format.space_after = Pt(3)
            run = p.add_run(value)
            run.bold = True
            run.font.size = Pt(10)
            run.font.color.rgb = RGBColor(25, 50, 85)
            continue
        if n == 0 and value == "Hemanth Chowdary Kavula":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p.add_run(value)
            r.bold = True
            r.font.size = Pt(14)
            continue
        if n <= 2 and current_section == "":
            p = doc.add_paragraph(value)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            if n == 1:
                for run in p.runs:
                    run.bold = True
            continue
        if value.startswith("•"):
            p = doc.add_paragraph(style="List Bullet")
            p.paragraph_format.left_indent = Inches(.24)
            p.paragraph_format.first_line_indent = Inches(-.15)
            p.add_run(value[1:].strip())
            continue
        p = doc.add_paragraph(value)
        if value.startswith(SKILL_PREFIXES):
            if ":" in value:
                label, rest = value.split(":", 1)
                p.clear()
                r = p.add_run(label + ":")
                r.bold = True
                p.add_run(rest)
        elif (" | " in value and current_section in {"PROFESSIONAL EXPERIENCE", "PROJECTS"}) or (
            value.startswith(("Master of Science", "Bachelor of Technology"))):
            for r in p.runs:
                r.bold = True
        elif value in {"Data Engineer", "Data Engineer Intern", "Junior Developer Intern"}:
            for r in p.runs:
                r.bold = True
        p.paragraph_format.keep_together = True
    # The reference has an Environment footer under each employer. Build the
    # footer exclusively from terms actually present in that junior employer's
    # original bullets; NEVER borrow technology claims from the senior PDF.
    from app.junior_format import TECH_TERMS
    job_headers = [
        (i, p.text.strip()) for i, p in enumerate(doc.paragraphs)
        if p.text.strip().startswith(EXPERIENCE_HEADINGS)
    ]
    project_index = next((i for i, p in enumerate(doc.paragraphs)
                          if p.text.strip() == "PROJECTS"), len(doc.paragraphs))
    if len(job_headers) == 3:
        for position in range(len(job_headers) - 1, -1, -1):
            start = job_headers[position][0]
            end = job_headers[position+1][0] if position+1 < len(job_headers) else project_index
            bullet_text = " ".join(
                p.text for p in doc.paragraphs[start+1:end]
                if "list" in (p.style.name or "").lower()
                or p.text.strip().startswith(("•", "●"))
            )
            # Build the terms from this experience only, preserve source order
            # where it matters and dedupe. Unknown terms are not added.
            found = []
            for term in TECH_TERMS:
                if re.search(r"(?<![A-Za-z0-9])" + re.escape(term)
                             + r"(?![A-Za-z0-9])", bullet_text, re.I):
                    if term not in found:
                        found.append(term)
            # The source-derived keywords, not the senior resume, populate
            # the visual Environment line.
            if found:
                doc.paragraphs[end].insert_paragraph_before(
                    "Environment: " + ", ".join(found[:15])
                )
    # Match the pasted-JD PDF's typography only. All wording remains junior.
    apply_junior_format(doc)
    output = io.BytesIO()
    doc.save(output)
    return output.getvalue()


def seed_default_master():
    """Return source-derived DOCX bytes from the private Railway configuration."""
    source = os.getenv("JUNIOR_BASE_RESUME_TEXT", "")
    if not source and SEED_TEXT_PATH.is_file():
        source = SEED_TEXT_PATH.read_text(encoding="utf-8")
    return from_pdf_text(source) if source else None
