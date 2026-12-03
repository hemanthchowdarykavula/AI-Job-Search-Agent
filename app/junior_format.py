"""Shared Paste Job Description PDF visual layout for the separate junior profile.

Content comes exclusively from the uploaded junior resume; the reference senior
PDF supplies typography, spacing and structural presentation ONLY.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

FORMAT_PATH = Path(__file__).resolve().parents[1] / "data" / "master_word_format.json"
STYLE_MARKER = "junior_reference_pdf_style_v3"
HEADING_NAMES = {"PROFESSIONAL SUMMARY", "TECHNICAL SKILLS", "PROFESSIONAL EXPERIENCE",
                 "PROJECTS", "EDUCATION", "PUBLICATIONS", "CERTIFICATIONS"}
EMPLOYER_PREFIXES = ("Fidelity Investments |", "Mastercard |", "Arshil Digital Private Limited |")
TECH_TERMS = (
    "Great Expectations", "Amazon Kinesis", "Apache Kafka", "AWS Glue", "Amazon EMR",
    "Amazon S3", "Delta Lake", "PySpark", "Spark SQL", "Snowflake", "Databricks",
    "SQL Server", "Power BI", "Star Schema", "AWS", "Python", "SQL", "Apache Spark",
    "Terraform", "Jenkins", "Git", "dbt", "MySQL", "Pandas", "ETL/ELT",
)
DATE_RE = re.compile(
    r"^(.*?)([ \t]{2,})((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
    r"\s+\d{4}\s*[-–]\s*(?:Present|[A-Za-z]+\s+\d{4}))$",
    re.I,
)
BLUE = "1F4E78"
JOB_BLUE = "2E75B5"
DATE_GRAY = "777777"

def _style():
    return json.loads(FORMAT_PATH.read_text(encoding="utf-8"))["style"]

def _font(run, pt, *, bold=None, color=None):
    run.font.name = "Calibri"
    run.font.size = Pt(pt)
    if bold is not None: run.bold = bold
    if color: run.font.color.rgb = RGBColor.from_string(color)
    return run

def _replace_runs(paragraph, segments, pt, color=None):
    paragraph.clear()  # Preserve paragraph style and numbering/indentation.
    for value, emphasized in segments:
        if value: _font(paragraph.add_run(value),pt,bold=emphasized,color=color)

def _emphasize(text, limit=3):
    ranges=[]
    for term in sorted(TECH_TERMS,key=len,reverse=True):
        m=re.search(r"(?<![A-Za-z0-9])"+re.escape(term)+r"(?![A-Za-z0-9])",text,re.I)
        if m and not any(m.start()<b and m.end()>a for a,b in ranges):
            ranges.append((m.start(),m.end()))
        if len(ranges)>=limit: break
    ranges.sort()
    parts=[]; start=0
    for a,b in ranges:
        if start<a: parts.append((text[start:a],False))
        parts.append((text[a:b],True)); start=b
    if start<len(text): parts.append((text[start:],False))
    return parts or [(text,False)]

def _rule(p):
    ppr=p._p.get_or_add_pPr()
    borders=ppr.find(qn("w:pBdr"))
    if borders is None:
        borders=OxmlElement("w:pBdr"); ppr.append(borders)
    bottom=borders.find(qn("w:bottom"))
    if bottom is None:
        bottom=OxmlElement("w:bottom"); borders.append(bottom)
    bottom.set(qn("w:val"),"single")
    bottom.set(qn("w:sz"),"6")
    bottom.set(qn("w:color"),JOB_BLUE)
    bottom.set(qn("w:space"),"2")

def _format_header(p, value, *, education=False):
    match=DATE_RE.match(value)
    if not match: return False
    left,_,dates=match.groups()
    p.clear()
    p.paragraph_format.tab_stops.add_tab_stop(Inches(7.42),WD_TAB_ALIGNMENT.RIGHT)
    if education:
        _font(p.add_run(left.strip()),9,bold=True)
    else:
        name,_,location=left.partition(" | ")
        _font(p.add_run(name.strip()),9.5,bold=True)
        if location: _font(p.add_run(" | "+location.strip()),9.25,bold=False)
    _font(p.add_run("\t"),9)
    _font(p.add_run(dates),8.8,bold=False,color=DATE_GRAY)
    return True

def apply_junior_format(doc, *, update_document_marker=True):
    """Match the reference senior PDF's centered header and compact page layout."""
    sec=doc.sections[0]
    sec.top_margin=Inches(.44); sec.bottom_margin=Inches(.46)
    sec.left_margin=Inches(.50); sec.right_margin=Inches(.50)
    sec.page_width=Inches(8.5); sec.page_height=Inches(11)
    normal=doc.styles["Normal"]
    normal.font.name="Calibri"; normal.font.size=Pt(9.15)
    normal.paragraph_format.space_after=Pt(1.2)
    normal.paragraph_format.line_spacing=1.0
    section=""
    # Section heading and employer rows are never turned into bullets.
    for i,p in enumerate(doc.paragraphs):
        value=p.text.strip()
        if not value: continue
        pf=p.paragraph_format
        pf.keep_together=False; pf.keep_with_next=False
        pf.widow_control=False
        pf.space_before=Pt(0)
        pf.space_after=Pt(1.3)
        if value in HEADING_NAMES:
            section=value
            p.alignment=WD_ALIGN_PARAGRAPH.LEFT
            pf.space_before=Pt(6.0)
            pf.space_after=Pt(5)
            _replace_runs(p,[(value,True)],9.8,BLUE)
            _rule(p)
        elif i==0 and "Hemanth" in value:
            p.alignment=WD_ALIGN_PARAGRAPH.CENTER
            pf.space_before=Pt(2)
            pf.space_after=Pt(3)
            _replace_runs(p,[(value,True)],15.4,BLUE)
        elif i==1 and section=="":
            p.alignment=WD_ALIGN_PARAGRAPH.CENTER
            pf.space_after=Pt(4)
            _replace_runs(p,[(value,False)],11.4,BLUE)
        elif i==2 and section=="":
            p.alignment=WD_ALIGN_PARAGRAPH.CENTER
            pf.space_after=Pt(7)
            _replace_runs(p,[(value,False)],9)
        elif value.startswith(EMPLOYER_PREFIXES):
            p.alignment=WD_ALIGN_PARAGRAPH.LEFT
            pf.space_before=Pt(4)
            pf.space_after=Pt(0)
            if not _format_header(p,value):
                name,sep,loc=value.partition(" | ")
                _replace_runs(p,[(name,True),(sep+loc,False)],9.5)
        elif value in {"Data Engineer","Data Engineer Intern","Junior Developer Intern"}:
            p.alignment=WD_ALIGN_PARAGRAPH.LEFT
            pf.space_after=Pt(1.1)
            _replace_runs(p,[(value,True)],9.5,JOB_BLUE)
        elif section=="TECHNICAL SKILLS" and ":" in value:
            label,rest=value.split(":",1)
            pf.space_after=Pt(.7)
            _replace_runs(p,[(label+":",True),(rest,False)],9)
        elif section in {"PROFESSIONAL EXPERIENCE","PROJECTS"} and (
            "list" in (p.style.name or "").lower() or value.startswith(("•","●"))):
            pf.left_indent=Inches(.40)
            pf.first_line_indent=Inches(-.18)
            pf.space_after=Pt(1.5)
            _replace_runs(p,_emphasize(value,3),9.05)
        elif value.startswith("Environment:"):
            label,rest=value.split(":",1)
            pf.space_before=Pt(0)
            pf.space_after=Pt(4)
            _replace_runs(p,[(label+":",True),(rest,False)],8.9)
        elif section=="PROFESSIONAL SUMMARY":
            p.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY
            pf.space_after=Pt(2)
            _replace_runs(p,_emphasize(value,6),9.2)
        elif section=="PROJECTS" and (" | GitHub" in value or " | Live Site" in value):
            pf.space_before=Pt(3)
            pf.space_after=Pt(1.5)
            _replace_runs(p,[(value,True)],9.4)
        elif section=="PROJECTS" and value.startswith("Technologies:"):
            label,rest=value.split(":",1)
            _replace_runs(p,[(label+":",True),(rest,False)],8.8)
        elif section=="EDUCATION" and value.startswith(("Master of Science","Bachelor of Technology")):
            pf.space_before=Pt(3)
            pf.space_after=Pt(0)
            match=DATE_RE.match(value)
            if match:
                left,_,dates=match.groups()
                p.clear()
                _font(p.add_run(left.strip()),9.4,bold=True)
                p.paragraph_format.tab_stops.add_tab_stop(Inches(7.42),WD_TAB_ALIGNMENT.RIGHT)
                _font(p.add_run("\t"),9)
                _font(p.add_run(dates),8.8,color=DATE_GRAY)
            else: _replace_runs(p,[(value,True)],9.4)
        elif section=="EDUCATION" and "|" in value:
            _replace_runs(p,[(value,False)],9)
            pf.space_after=Pt(1.5)
        elif section in {"PUBLICATIONS","CERTIFICATIONS"}:
            _replace_runs(p,[(value,False)],8.9)
            pf.space_after=Pt(.8)
    if update_document_marker: doc.core_properties.keywords=STYLE_MARKER
    return doc

def validate_junior_format(docx_path):
    """Check visual invariants observable in the user's reference PDF."""
    doc=Document(str(docx_path))
    reasons=[]; p=doc.paragraphs
    if doc.core_properties.keywords!=STYLE_MARKER: reasons.append("wrong junior style version")
    if not p or p[0].alignment!=WD_ALIGN_PARAGRAPH.CENTER: reasons.append("name not centered")
    if len(p)<3 or p[1].alignment!=WD_ALIGN_PARAGRAPH.CENTER or p[2].alignment!=WD_ALIGN_PARAGRAPH.CENTER:
        reasons.append("headline/contact not centered")
    if not p or not p[0].runs or not p[0].runs[0].font.color.rgb:
        reasons.append("name not blue")
    for name in ("PROFESSIONAL SUMMARY","TECHNICAL SKILLS","PROFESSIONAL EXPERIENCE","EDUCATION"):
        rows=[row for row in p if row.text.strip()==name]
        if not rows: reasons.append("missing "+name)
        elif not rows[0]._p.xpath("./w:pPr/w:pBdr/w:bottom"):
            reasons.append("missing blue rule under "+name)
    employers=[row for row in p if row.text.startswith(EMPLOYER_PREFIXES)]
    env=[row for row in p if row.text.startswith("Environment:")]
    if len(employers)!=3: reasons.append("three distinct junior employer headings required")
    if len(env)!=3: reasons.append("an Environment footer is required for each employer")
    if not all("\t" in row.text for row in employers): reasons.append("employer dates not right-aligned")
    if not any(run.bold for row in p for run in row.runs if len(run.text)>3):
        reasons.append("selective bold highlighting missing")
    return {"passed":not reasons,"reasons":reasons,
            "format_source":"user_reference_pasted_job_description_pdf",
            "style_version":STYLE_MARKER}
