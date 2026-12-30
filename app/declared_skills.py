"""Persistent, profile-isolated, candidate-declared technical skills.

A saved declaration is adequate for a Technical Skills entry. It is not
permission to attribute a skill to an employer, claim a certification, or infer
years of experience. The JD itself can suggest skills but never saves them.
"""
from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import re
import tempfile
import threading

_LOCK=threading.RLock()
ROOT=Path(__file__).resolve().parents[1]
CATEGORIES=("Programming Languages","Data Integration & Orchestration",
            "Big Data & Data Processing","Cloud Platforms (AWS)",
            "Cloud Platforms (Azure)","Cloud Platforms (GCP)","Data Warehousing",
            "Databases","Data Modeling","Data Quality & Governance","DevOps & CI/CD",
            "AI/ML Data Engineering","Data Visualization & BI","APIs & Integration",
            "Other Technical Skills")

def _path(profile, state_dir=None):
    if profile not in ("primary","profile2"):
        raise ValueError("Unknown profile")
    root=Path(state_dir) if state_dir is not None else Path(os.getenv("JOB_AGENT_STATE_DIR",ROOT/"generated"))
    return root/"candidate_skill_inventory"/(profile+".json")

def _valid_label(value):
    value=str(value or "").strip()
    if not 1<=len(value)<=80 or re.search(r"[\x00-\x1f\x7f<>]",value) or not re.search(r"[a-zA-Z0-9]",value):
        raise ValueError("Use a concise technical skill name (maximum 80 characters).")
    return value

def read(profile="primary", state_dir=None):
    path=_path(profile,state_dir)
    if not path.is_file():
        return []
    with _LOCK:
        rows=json.loads(path.read_text(encoding="utf-8"))
    return rows if isinstance(rows,list) else []

def _write(path,rows):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile("w",encoding="utf-8",dir=path.parent,delete=False) as f:
        json.dump(rows,f,ensure_ascii=False,indent=2)
        temp=Path(f.name)
    try:
        os.replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)

def save(profile, category, skills, *, attested, state_dir=None):
    if attested is not True:
        raise ValueError("Confirm that these are skills you know before saving.")
    category=_valid_label(category)
    if not isinstance(skills,list) or not 1<=len(skills)<=100:
        raise ValueError("Enter between 1 and 100 skills.")
    values=[_valid_label(s) for s in skills]
    with _LOCK:
        rows=read(profile,state_dir)
        keys={str(r.get("value","")).casefold() for r in rows}
        for value in values:
            if value.casefold() not in keys:
                rows.append({"category":category,"value":value,"source":"candidate_declared_general_skill"})
                keys.add(value.casefold())
        if len(rows)>200:
            raise ValueError("Keep your saved inventory to at most 200 skills.")
        _write(_path(profile,state_dir),rows)
    return rows

def remove(profile, value, *, state_dir=None):
    with _LOCK:
        rows=[r for r in read(profile,state_dir) if r.get("value","").casefold()!=str(value).casefold()]
        _write(_path(profile,state_dir),rows)
    return rows

def overlay(master, description, profile, matches, *, state_dir=None):
    """Only include attested skills relevant to the actual JD; preserve roles."""
    out=deepcopy(master)
    for row in read(profile,state_dir):
        value=row["value"]
        # Retain any proficiency qualifier exactly as declared in the resume.
        term=re.sub(r"\s*\((?:basic|beginner|familiarity|training|coursework)\)\s*$","",value,flags=re.I)
        if not matches(term,description or ""):
            continue
        skills=out.setdefault("skills",{})
        existing=[v for values in skills.values() for v in values]
        if not any(str(v).casefold()==value.casefold() for v in existing):
            skills.setdefault(row["category"],[]).append(value)
        out.setdefault("supplemental_general_skills",[]).append({"category":row["category"],"value":value,
            "provenance":"Candidate-declared general skill; no employer attribution, duration or achievement implied."})
    return out

def suggestions(rows,master,saved,matches):
    """Read-only terms from actual audited JD matrices; no automatic saving."""
    present="\n".join(str(v) for values in master.get("skills",{}).values() for v in values)
    present+="\n"+"\n".join(row["value"] for row in saved)
    seen=set()
    result=[]
    from app.resume_generator import jd_skill_terms
    for job in rows:
        if not job.get("description_complete"):
            continue
        for term in jd_skill_terms(job.get("description") or ""):
            if term.casefold() not in seen and not matches(term,present):
                seen.add(term.casefold())
                result.append({"value":term,"job":str(job.get("company") or "")})
                if len(result)>=30:return result
        for req in (job.get("ats_audit") or {}).get("requirement_matrix",[]):
            if req.get("type") not in ("skill","experience") or req.get("ats_match")=="full":
                continue
            for group in req.get("keyword_groups",[]):
                for term in group:
                    if not isinstance(term,str) or len(term)>80 or matches(term,present) or term.casefold() in seen:
                        continue
                    try: term=_valid_label(term)
                    except ValueError: continue
                    seen.add(term.casefold())
                    result.append({"value":term,"job":str(job.get("company") or "")})
                    if len(result)>=30:
                        return result
    return result
