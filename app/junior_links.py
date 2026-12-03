"""Restore clickable links from the user's original JUNIOR resume PDF.

The reference senior PDF is a visual template only. This module never reads
senior resume hyperlinks or text. URL data is stored in Railway's private
JUNIOR_BASE_RESUME_LINKS_JSON setting, transcribed from the user's uploaded
junior PDF's original hyperlink annotations.
"""
from __future__ import annotations

import json
import os
from copy import deepcopy
from urllib.parse import urlsplit

from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

LINK_CONFIG_ENV = "JUNIOR_BASE_RESUME_LINKS_JSON"


def get_link_config():
    raw = os.getenv(LINK_CONFIG_ENV, "{}")
    try:
        config = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(config, dict):
        return {}
    safe = {}
    for key, url in config.items():
        if not isinstance(key, str) or not isinstance(url, str):
            continue
        parsed = urlsplit(url)
        if (parsed.scheme == "https" and parsed.netloc and not parsed.username
                and not parsed.password) or (parsed.scheme == "mailto" and parsed.path):
            safe[key] = url
    return safe


def _links_for_paragraph(value, urls):
    """Select only exact visible labels from the uploaded junior resume."""
    requests = []
    if "@" in value and "linkedin.com/in/" in value:
        for key, label in (
            ("email", "hemanthchowdarykavula10@gmail.com"),
            ("linkedin", "linkedin.com/in/hemanthchowdarykavula"),
            ("website", "hemanthkavula.com"),
        ):
            if key in urls and label in value:
                requests.append((label, urls[key], value.find(label)))
    elif "Customer Lifetime Value (CLV) & Churn Prediction" in value:
        if urls.get("clv_github") and "GitHub" in value:
            requests.append(("GitHub", urls["clv_github"], value.rfind("GitHub")))
    elif "Pizza Sales Analysis" in value:
        if urls.get("pizza_github") and "GitHub" in value:
            requests.append(("GitHub", urls["pizza_github"], value.rfind("GitHub")))
    elif "Personal Portfolio Website" in value:
        if urls.get("portfolio_github") and "GitHub" in value:
            requests.append(("GitHub", urls["portfolio_github"], value.find("GitHub")))
        if urls.get("portfolio_live") and "Live Site" in value:
            requests.append(("Live Site", urls["portfolio_live"], value.find("Live Site")))
    elif "Age and Gender Prediction using Gated Residual Attention Network" in value:
        if urls.get("publication") and "View Publication" in value:
            requests.append(("View Publication", urls["publication"], value.find("View Publication")))
    elif "SQL (Advanced) Skill Certification" in value:
        if urls.get("cert_sql") and "Verify" in value:
            requests.append(("Verify", urls["cert_sql"], value.rfind("Verify")))
    elif "AWS Academy Cloud Foundations" in value:
        if urls.get("cert_aws") and "Verify" in value:
            requests.append(("Verify", urls["cert_aws"], value.rfind("Verify")))
    elif "Foundations: Data, Data, Everywhere" in value:
        if urls.get("cert_coursera") and "Verify" in value:
            requests.append(("Verify", urls["cert_coursera"], value.rfind("Verify")))
    return sorted(requests, key=lambda row: row[2])


def _add_hyperlink(paragraph, visible, uri, rpr):
    """External clickable Word relationship, preserved by LibreOffice to PDF."""
    rid = paragraph.part.relate_to(uri, RT.HYPERLINK, is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), rid)
    run = OxmlElement("w:r")
    properties = deepcopy(rpr) if rpr is not None else OxmlElement("w:rPr")
    # The link should be identifiable but not disrupt the reference layout.
    color = properties.find(qn("w:color"))
    if color is None:
        color = OxmlElement("w:color")
        properties.append(color)
    color.set(qn("w:val"), "0563C1")
    under = properties.find(qn("w:u"))
    if under is None:
        under = OxmlElement("w:u")
        properties.append(under)
    under.set(qn("w:val"), "single")
    run.append(properties)
    txt = OxmlElement("w:t")
    txt.text = visible
    run.append(txt)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


def _plain_run(paragraph, value, rpr):
    if not value:
        return
    run = paragraph.add_run(value)
    if rpr is not None:
        run._r.insert(0, deepcopy(rpr))


def restore_junior_links(document, config=None):
    """Idempotently reapply the source junior PDF's clickable links.

    Ignores headings that have no supported source URL, never invents
    destinations, and does not alter any unrelated resume text.
    """
    urls = config if config is not None else get_link_config()
    if not urls:
        return {"links": 0, "missing": ["private junior source URL config unavailable"]}
    inserted = 0
    for paragraph in document.paragraphs:
        visible = paragraph.text
        requests = _links_for_paragraph(visible, urls)
        if not requests:
            continue
        # Preserve the original paragraph style; hyperlink labels were in
        # unlinked source PDF text and are replaced by live relationships.
        first = next((r for r in paragraph.runs if r.text), None)
        rpr = deepcopy(first._r.rPr) if first is not None else None
        paragraph.clear()
        index = 0
        for label, url, start in requests:
            if start < index or start < 0:
                continue
            _plain_run(paragraph, visible[index:start], rpr)
            _add_hyperlink(paragraph, label, url, rpr)
            index = start + len(label)
            inserted += 1
        _plain_run(paragraph, visible[index:], rpr)
    return {"links": inserted, "missing": []}


def inspect_hyperlink_relationships(docx_path):
    """Check that the saved Word document embeds real clickable external URLs."""
    from docx import Document
    doc = Document(str(docx_path))
    uris = [
        rel.target_ref for rel in doc.part.rels.values()
        if rel.reltype == RT.HYPERLINK and rel.is_external
    ]
    return {"count": len(uris), "has_projects": any("github.com/" in x for x in uris),
            "has_certifications": any("certificates/" in x for x in uris)}
