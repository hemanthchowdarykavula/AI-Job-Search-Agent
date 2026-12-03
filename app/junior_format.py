"""Junior resume typography and layout from the shared approved Word format.

The content source stays the separate user-provided junior resume. Format
settings are borrowed from the same data/master_word_format.json used by the
Paste Job Description renderer; never import senior employment content.
"""
from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

FORMAT_PATH = Path(__file__).resolve().parents[1] / "data" / "master_word_format.json"
STYLE_MARKER = "junior_shared_word_format_v2"
HEADING_NAMES = {"PROFESSIONAL SUMMARY", "TECHNICAL SKILLS", "PROFESSIONAL EXPERIENCE",
                 "PROJECTS", "EDUCATION", "PUBLICATIONS", "CERTIFICATIONS"}
EMPLOYER_PREFIXES = ("Fidelity Investments |", "Mastercard |", "Arshil Digital Private Limited |")
TECH_TERMS = (
    "Great Expectations", "Amazon Kinesis", "Apache Kafka", "AWS Glue", "Amazon EMR",
    "Amazon S3", "Delta Lake", "PySpark", "Spark SQL", "Snowflake", "Databricks",
    "SQL Server", "Power BI", "Star Schema", "Data Engineer", "Python", "SQL",
    "Apache Spark", "Terraform", "Jenkins", "Git", "dbt", "MySQL", "Pandas",
)
DATE_RE = re.compile(
    r"^(.*?)([ \t]{2,})((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
    r"\s+\d{4}\s*[-–]\s*(?:Present|[A-Za-z]+\s+\d{4}))$",
    re.I,
)


def _style():
    return json.loads(FORMAT_PATH.read_text(encoding="utf-8"))["style"]


def _font(run, pt, *, bold=None, color=None):
    run.font.name = "Calibri"
    run.font.size = Pt(pt)
    if bold is not None:
        run.bold = bold
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    return run


def _replace_runs(paragraph, segments, pt, color=None):
    # Remove stale zero-length runs; leave the paragraph's pPr/style intact.
    paragraph.clear()
    for value, emphasized in segments:
        if value:
            _font(paragraph.add_run(value), pt, bold=emphasized, color=color)


def _emphasize(text, limit=3):
    hits = []
    for term in sorted(TECH_TERMS, key=lambda x:-len(x)):
        for match in re.finditer(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])",text,re.I):
            if not any(match.start()<b and match.end()>a for a,b in hits):
                hits.append((match.start(),match.end()))
            break
        if len(hits)>=limit:
            break
    hits.sort()
    segments=[]; cursor=0
    for a,b in hits:
        if cursor<a: segments.append((text[cursor:a],False))
        segments.append((text[a:b],True)); cursor=b
    if cursor<len(text): segments.append((text[cursor:],False))
    return segments or [(text,False)]


def _format_header(p, value, cfg, *, education=False):
    match = DATE_RE.match(value)
    if not match:
        # Some PDF lines already use a tab, or irregular alignment: preserve
        # dates in place rather than inventing or dropping history.
        return False
    left, _, dates = match.groups()
    p.clear()
    from docx.enum.text import WD_TAB_ALIGNMENT
    p.paragraph_format.tab_stops.add_tab_stop(Inches(cfg.get("right_tab_in",7.45)),
                                              WD_TAB_ALIGNMENT.RIGHT)
    pt = cfg["body_pt"] if education else cfg["company_pt"]
    _font(p.add_run(left.strip()),pt,bold=not education,
          color=None if education else cfg["dark_blue_hex"])
    p.add_run("\t")
    _font(p.add_run(dates),cfg["body_pt"],color=cfg["date_gray_hex"])
    return True


def apply_junior_format(doc, *, update_document_marker=True):
    """Re-style original junior document exactly by format tokens, not senior facts."""
    cfg=_style()
    section=doc.sections[0]
    section.top_margin=Inches(cfg["top_margin_in"])
    section.bottom_margin=Inches(cfg["bottom_margin_in"])
    section.left_margin=Inches(cfg["left_margin_in"])
    section.right_margin=Inches(cfg["right_margin_in"])
    normal=doc.styles["Normal"]
    normal.font.name="Calibri"
    normal.font.size=Pt(cfg["body_pt"])
    normal.paragraph_format.line_spacing=1.0
    normal.paragraph_format.space_after=Pt(1.8)
    current=""
    for idx,p in enumerate(doc.paragraphs):
        value=p.text.strip()
        if not value: continue
        p.paragraph_format.keep_with_next=False
        p.paragraph_format.keep_together=False
        p.paragraph_format.widow_control=True
        if value in HEADING_NAMES:
            current=value
            p.alignment=WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.space_before=Pt(6 if idx else 0)
            p.paragraph_format.space_after=Pt(3)
            _replace_runs(p,[(value,True)],cfg["section_heading_pt"],cfg["dark_blue_hex"])
        elif idx==0 and "Hemanth" in value:
            p.alignment=WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.space_after=Pt(cfg["name_after_pt"])
            _replace_runs(p,[(value,True)],cfg["name_pt"],cfg["dark_blue_hex"])
        elif idx==1 and current=="":
            p.alignment=WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.space_after=Pt(cfg["headline_after_pt"])
            _replace_runs(p,[(value,True)],cfg["headline_pt"],cfg["job_blue_hex"])
        elif idx==2 and current=="":
            p.alignment=WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.space_after=Pt(cfg["contact_after_pt"])
            _replace_runs(p,[(value,False)],cfg["contact_pt"])
        elif value.startswith(EMPLOYER_PREFIXES):
            p.alignment=WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.space_before=Pt(3)
            p.paragraph_format.space_after=Pt(cfg["company_after_pt"])
            if not _format_header(p,value,cfg):
                _replace_runs(p,[(value,True)],cfg["company_pt"],cfg["dark_blue_hex"])
        elif value in {"Data Engineer","Data Engineer Intern","Junior Developer Intern"}:
            p.alignment=WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.space_after=Pt(cfg["job_title_after_pt"])
            _replace_runs(p,[(value,True)],cfg["job_title_pt"],cfg["job_blue_hex"])
        elif current=="TECHNICAL SKILLS" and ":" in value:
            label,rest=value.split(":",1)
            p.paragraph_format.space_after=Pt(cfg["skills_row_after_pt"])
            _replace_runs(p,[(label+":",True),(rest,False)],cfg["body_pt"])
        elif current in {"PROFESSIONAL EXPERIENCE","PROJECTS"} and (
            "list" in (p.style.name or "").lower() or value.startswith("•")):
            p.paragraph_format.left_indent=Inches(cfg["bullet_left_indent_in"])
            p.paragraph_format.first_line_indent=Inches(cfg["bullet_hanging_indent_in"])
            p.paragraph_format.space_after=Pt(cfg["bullet_after_pt"])
            _replace_runs(p,_emphasize(value,2),cfg["body_pt"])
        elif current=="PROFESSIONAL SUMMARY":
            p.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.space_after=Pt(4)
            _replace_runs(p,_emphasize(value,6),cfg["summary_pt"])
        elif current=="PROJECTS" and (" | GitHub" in value or " | Live Site" in value):
            p.paragraph_format.space_before=Pt(3)
            _replace_runs(p,[(value,True)],cfg["job_title_pt"],cfg["job_blue_hex"])
        elif current=="PROJECTS" and value.startswith("Technologies:"):
            label,rest=value.split(":",1)
            _replace_runs(p,[(label+":",True),(rest,False)],cfg["body_pt"])
        elif current=="EDUCATION" and value.startswith(("Master of Science","Bachelor of Technology")):
            p.paragraph_format.space_before=Pt(4)
            _format_header(p,value,cfg,education=True)
            if not p.runs or not p.text.strip():
                _replace_runs(p,[(value,True)],cfg["education_degree_pt"])
            else:
                for run in p.runs:
                    if run.text.strip() and not re.search(r"\\b(?:19|20)\\d{2}\\b",run.text):
                        run.bold=True
        else:
            if current=="EDUCATION" and "|" in value:
                _font(p.runs[0],cfg["body_pt"]) if p.runs else None
            elif current in {"CERTIFICATIONS","PUBLICATIONS"}:
                _replace_runs(p,[(value,False)],cfg["body_pt"])
    if update_document_marker:
        doc.core_properties.keywords=STYLE_MARKER
    return doc


def validate_junior_format(docx_path):
    """Hard gate style parity with the approved shared format record."""
    from docx import Document
    doc=Document(str(docx_path))
    cfg=_style()
    reasons=[]
    if doc.core_properties.keywords!=STYLE_MARKER:
        reasons.append("missing shared-format marker")
    sec=doc.sections[0]
    if abs(sec.left_margin.inches-cfg["left_margin_in"])>.02:
        reasons.append("left margin differs")
    if abs(sec.right_margin.inches-cfg["right_margin_in"])>.02:
        reasons.append("right margin differs")
    names=[p.text.strip() for p in doc.paragraphs]
    for name in ("PROFESSIONAL SUMMARY","TECHNICAL SKILLS","PROFESSIONAL EXPERIENCE","EDUCATION"):
        if name not in names: reasons.append("missing "+name)
    for p in doc.paragraphs:
        if p.text.strip() in HEADING_NAMES:
            if not p.runs or not p.runs[-1].bold:
                reasons.append("heading style missing: "+p.text)
    if not doc.paragraphs or doc.paragraphs[0].alignment!=WD_ALIGN_PARAGRAPH.LEFT:
        reasons.append("header not left aligned")
    if not any(r.bold for p in doc.paragraphs for r in p.runs if len(r.text)>3):
        reasons.append("missing selective emphasis")
    return {"passed":not reasons,"reasons":reasons,"format_source":"shared_pasted_jd_master_word_format",
            "name_font_pt":cfg["name_pt"],"body_font_pt":cfg["body_pt"]}
