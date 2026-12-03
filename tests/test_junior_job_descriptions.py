"""Junior Data Engineer is an isolated fourth resume path, not a senior-profile alias."""
import io
from pathlib import Path

import pytest
from docx import Document
from fastapi import HTTPException

from app import junior_job_descriptions as junior


@pytest.fixture
def junior_workspace(monkeypatch, tmp_path):
    root = tmp_path / "junior_data_engineer"
    monkeypatch.setattr(junior, "JUNIOR_DIR", root)
    monkeypatch.setattr(junior, "MASTER_PATH", root / "master.docx")
    monkeypatch.setattr(junior, "STATE_FILE", root / "jobs.json")
    monkeypatch.setattr(junior, "ARTIFACT_DIR", root / "resumes")
    return root


def master_docx(summary="Python and SQL for building reliable data pipelines and reporting workflows."):
    doc = Document()
    doc.add_paragraph("Junior Resume Applicant")
    doc.add_paragraph("applicant@example.com")
    doc.add_paragraph("PROFESSIONAL SUMMARY")
    doc.add_paragraph(summary)
    doc.add_paragraph("TECHNICAL SKILLS")
    doc.add_paragraph("Python, SQL, Spark")
    doc.add_paragraph("PROFESSIONAL EXPERIENCE")
    doc.add_paragraph("Internship — Example Employer")
    doc.add_paragraph("May 2025 – August 2025")
    doc.add_paragraph("Implemented SQL transformations for reporting pipelines.", style="List Bullet")
    doc.add_paragraph("EDUCATION")
    doc.add_paragraph("Master of Science in Computer Science")
    output = io.BytesIO()
    doc.save(output)
    return output.getvalue()


JD = ("Junior Data Engineer: Python and SQL development, basic ETL, "
      "relational database queries, data cleaning, collaborating with the "
      "engineering team and writing documentation for reporting pipelines.")


def test_junior_master_is_private_and_does_not_replace_senior(junior_workspace):
    from app.master_resume import MASTER_RESUME_PATH
    original = MASTER_RESUME_PATH.read_bytes()
    result = junior.set_master_docx(master_docx())
    assert result["configured"] and result["paragraph_count"] >= 5
    assert junior.MASTER_PATH.is_file()
    assert MASTER_RESUME_PATH.read_bytes() == original
    assert junior.get_profile()["configured"] is True


def test_invalid_master_is_rejected(junior_workspace):
    with pytest.raises(ValueError):
        junior.set_master_docx(b"%PDF-1.4")
    with pytest.raises(ValueError):
        junior.set_master_docx(b"PKnot_a_real_docx")


def test_jd_job_separated_by_uploaded_master_hash(junior_workspace):
    junior.set_master_docx(master_docx())
    first = junior.add_description(junior.JuniorDescription(description=JD, company="Example"))
    second = junior.add_description(junior.JuniorDescription(description=JD, company="Example"))
    assert first["key"] == second["key"]
    assert first["posting_verified"] is False
    assert first["tailoring_profile"] == "junior_data_engineer"
    assert not first["resume_url"]
    assert len(junior.list_jobs()["jobs"]) == 1
    junior.set_master_docx(master_docx("SQL and Python used to support reproducible data validation and dashboards."))
    another = junior.add_description(junior.JuniorDescription(description=JD, company="Example"))
    assert first["key"] != another["key"]
    assert len(junior.list_jobs()["jobs"]) == 2


def test_only_prose_and_bullets_editable(junior_workspace):
    original = Document(io.BytesIO(master_docx()))
    edits = junior._editable_paragraphs(original)
    texts = dict(edits)
    assert any("reporting workflows" in line for line in texts.values())
    assert any("SQL transformations" in line for line in texts.values())
    assert not any("Example Employer" in line for line in texts.values())
    assert not any("May 2025" in line for line in texts.values())
    assert not any("Master of Science" in line for line in texts.values())


def test_generation_changes_only_allowed_paragraphs(junior_workspace, monkeypatch):
    junior.set_master_docx(master_docx())
    submitted = junior.add_description(junior.JuniorDescription(description=JD))
    source = Document(junior.MASTER_PATH)
    source_paragraphs = [p.text for p in source.paragraphs]
    permitted = junior._editable_paragraphs(source)
    idx = next(i for i, text in permitted if "SQL transformations" in text)

    def mock_edits(jd, original, selected):
        return [
            {"index": idx, "text": "Implemented SQL data transformations for reporting pipelines."},
            {"index": idx, "text": "Invented 800 cloud platforms and 99 patents."},
            {"index": 0, "text": "Change the candidate's name"},
        ]

    monkeypatch.setattr(junior, "_openai_edits", mock_edits)
    monkeypatch.setattr(junior, "_find_office", lambda: "/mock/soffice")
    def convert(docx, pdf):
        Path(pdf).write_bytes(b"%PDF-1.4\n%%EOF")
        return True, "ok"
    monkeypatch.setattr(junior, "_native_convert", convert)
    monkeypatch.setattr(junior, "validate_junior_format", lambda _: {"passed": True, "reasons": []})

    class PdfStub:
        pages = [
            type("Page", (), {"extract_text": lambda self: (
                "Junior Resume Applicant\n" + "Python SQL resume " * 35
            )})(),
            type("Page", (), {"extract_text": lambda self: (
                "Projects and education " * 18
            )})(),
        ]
    monkeypatch.setattr(junior, "PdfReader", lambda _: PdfStub())
    done = junior.process_description(submitted["key"])
    assert done["status"] == "RESUME_READY"
    assert done["next_action"] == "READY_TO_APPLY"
    assert done["ats_audit"]["target"] == 95
    assert done["ats_audit"]["quality_heuristics_are_advisory"] is True
    assert done["resume_url"] and done["docx_url"]
    rendered = Document(junior._state()["jobs"][submitted["key"]]["resume_path"])
    after = [p.text for p in rendered.paragraphs]
    assert after[idx] == "Implemented SQL data transformations for reporting pipelines."
    for i, before in enumerate(source_paragraphs):
        if i != idx:
            assert after[i] == before


def test_junior_routes_and_all_four_dashboard_navigation():
    from app.dashboard import app
    routes = {route.path for route in app.routes}
    assert {"/junior-data-engineer", "/api/junior-jds", "/api/junior-jds/profile",
            "/junior-resume/{key}/{kind}"} <= routes
    assert "Junior Data Engineer" in junior.PAGE
    root = Path(__file__).resolve().parents[1]
    for name in ("dashboard.py", "manual_job_links.py", "pasted_job_descriptions.py"):
        assert "/junior-data-engineer" in (root / "app" / name).read_text(encoding="utf-8")


def test_saved_pdf_seed_requires_no_repeat_upload(junior_workspace, monkeypatch):
    source = (
        "Hemanth Chowdary Kavula\n"
        "Data Engineer\n"
        "PROFESSIONAL SUMMARY\n"
        "Data engineer with Python and SQL skills building ETL data processing pipelines.\n"
        "TECHNICAL SKILLS\n"
        "Programming Languages: Python, SQL, Java\n"
        "PROFESSIONAL EXPERIENCE\n"
        "Fidelity Investments | Jersey City, NJ | Jan 2026 – Present\n"
        "Data Engineer\n"
        "• Built SQL transformations for reporting datasets.\n"
        "PROJECTS\n"
        "Example Project | GitHub\n"
        "• Developed Python analytics scripts and SQL reports.\n"
        "EDUCATION\n"
        "Master of Science in Computer Science\n"
        "Rowan University\n"
    )
    monkeypatch.setenv("JUNIOR_BASE_RESUME_TEXT", source)
    assert not junior.MASTER_PATH.exists()
    profile = junior.get_profile()
    assert profile["configured"] is True
    assert profile["source"] == "user_supplied_pdf_2026_12_03"
    assert junior.MASTER_PATH.is_file()
    doc = Document(junior.MASTER_PATH)
    full = "\n".join(p.text for p in doc.paragraphs)
    assert "Fidelity Investments" in full
    assert "Rowan University" in full
    row = junior.add_description(junior.JuniorDescription(description=JD))
    assert row["key"].startswith("junior-jd-")
    assert row["master_sha256"] == profile["sha256"]


def test_junior_route_uses_same_pasted_jd_pipeline_without_senior_master(junior_workspace, monkeypatch):
    junior.set_master_docx(master_docx())
    row = junior.add_description(junior.JuniorDescription(description=JD, company="Example", url="https://example.org/jobs/123"))
    called = []
    target = junior.ARTIFACT_DIR / row["key"] / "r1"
    target.mkdir(parents=True)
    docx = target / "junior.docx"
    pdf = target / "junior.pdf"
    docx.write_bytes(master_docx())
    pdf.write_bytes(b"%PDF\n" + b"content" * 50)

    def fake_shared(raw, *, artifact_dir, work_dir):
        called.append((raw, artifact_dir, work_dir))
        return {"next_action": "READY_TO_APPLY", "resume_path": str(docx),
                "pdf_path": str(pdf), "ats_audit": {
                    "passed": True, "strict_audit_passed": False,
                    "internal_ats_score": 87, "target": 95,
                    "unsupported_jd_requirements": ["Some unsupported requirement"],
                }, "artifact_validation": {"passed": True, "page_count": 2},
                "resume_tailoring_policy": {"mode": "FULL_JD"}}

    monkeypatch.setattr(junior.manual_job_links, "run_shared_resume_pipeline", fake_shared)
    saved = junior.process_description(row["key"])
    assert saved["status"] == "RESUME_READY"
    assert saved["ats_audit"]["internal_ats_score"] == 87
    assert saved["ats_audit"]["target"] == 95
    assert saved["docx_url"] and saved["resume_url"]
    assert len(called) == 1
    raw, artifact_dir, work_dir = called[0]
    assert raw["resume_profile"] == "junior_data_engineer"
    assert raw["posting_verified"] is False
    assert raw["application_route"] == "PASTED_JD"
    assert artifact_dir == junior.ARTIFACT_DIR
    assert work_dir == junior.JUNIOR_DIR / "work"
    assert junior.confirm_submitted(row["key"])["job"]["application_status"] == "SUBMITTED_CONFIRMED"


def test_junior_ui_reuses_complete_pasted_jd_ui():
    from app.pasted_job_descriptions import PAGE as senior_page
    assert '<select id="statusFilter"' in senior_page
    assert '<select id="statusFilter"' in junior.PAGE
    assert 'id="dateFilter"' in junior.PAGE
    assert "Mark Applied" in junior.PAGE
    assert "Download Word" in junior.PAGE
    assert "View PDF" in junior.PAGE
    assert "/api/junior-jds" in junior.PAGE
    assert "/api/pasted-jds" not in junior.PAGE
    assert "Junior Data Engineer — Paste Job Description" in junior.PAGE


def test_junior_audit_discloses_unsupported_jd_requirements(junior_workspace):
    from app.junior_resume_audit import audit_junior_resume
    junior.set_master_docx(master_docx())
    r = audit_junior_resume(
        {"title": "Junior Data Engineer", "description": (
            "Must have SQL, PySpark, Snowflake, Kubernetes and Google Cloud experience "
            "developing data workflows and cloud systems for analytics teams."
        )},
        junior.MASTER_PATH, junior.MASTER_PATH, pdf_page_count=2,
    )
    assert r["target"] == 95
    assert r["quality_gates"]["structure"] is True
    assert r["strict_audit_passed"] is False
    assert r["internal_ats_score"] < 95 or r["unsupported_jd_requirements"]
    assert "source_supported_requirements" in r
    assert "unsupported_jd_requirements" in r
    assert r["target_evidence_feasible"] is False or r["source_evidence_ceiling_estimate"] >= 95
    assert r["note"].startswith("Internal ATS estimate")


def test_real_shared_wrapper_selects_junior_pipeline(junior_workspace, monkeypatch):
    """Exercise production shared report/manifest path without billing an LLM."""
    import json
    from app import manual_job_links
    from app import junior_shared_pipeline

    junior.set_master_docx(master_docx())
    row = junior.add_description(junior.JuniorDescription(description=JD, company="Example"))
    called = []

    def fake_generate(item, master_blob):
        called.append((item["key"], len(master_blob)))
        folder = junior.ARTIFACT_DIR / item["key"] / "r1"
        folder.mkdir(parents=True, exist_ok=True)
        docx = folder / "tailored.docx"
        pdf = folder / "tailored.pdf"
        docx.write_bytes(master_blob)
        pdf.write_bytes(b"%PDF" + b"dummy" * 60)
        return str(docx), str(pdf), 1, 2

    monkeypatch.setattr(junior, "_make_resume", fake_generate)
    raw = {
        "external_id": row["key"], "company": row["company"],
        "title": row["title"], "description": JD, "source": "pasted_jd",
        "application_route": "PASTED_JD", "resume_profile": "junior_data_engineer",
        "master_sha256": row["master_sha256"],
        "description_complete": True, "description_usable": True,
        "tailoring_mode": "FULL_JD", "posting_verified": False,
    }
    result = manual_job_links.run_shared_resume_pipeline(
        raw, artifact_dir=junior.ARTIFACT_DIR,
        work_dir=junior.JUNIOR_DIR / "shared_work")
    assert result["next_action"] == "READY_TO_APPLY"
    assert result["ats_audit"]["target"] == 95
    assert result["resume_tailoring_policy"]["same_pipeline_stages_as_pasted_jd"]
    assert result["artifact_validation"]["page_count"] == 2
    assert len(called) == 1 and called[0][0] == row["key"]
    assert Path(result["resume_path"]).is_file()
    assert Path(result["pdf_path"]).is_file()


def test_junior_api_uses_production_json_mode_and_reasons(monkeypatch):
    import json
    from app import junior_job_descriptions as junior
    request_bodies = []
    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self,*args): return False
        def read(self):
            return json.dumps({"output": [{"type": "message", "content": [
                {"type": "output_text", "text": json.dumps({"edits": [
                    {"index": 3, "text": "Built reliable SQL pipelines."}
                ]})}
            ]}]}).encode("utf-8")
    def fake_urlopen(req, timeout=None):
        request_bodies.append(json.loads(req.data.decode("utf-8")))
        return FakeResponse()
    monkeypatch.setenv("OPENAI_API_KEY", "local_test_placeholder_not_a_real_key")
    monkeypatch.setenv("RESUME_LLM_MODEL", "gpt-6")
    monkeypatch.setenv("RESUME_LLM_REASONING_EFFORT", "medium")
    monkeypatch.setenv("RESUME_LLM_SERVICE_TIER", "default")
    monkeypatch.setattr(junior.request, "urlopen", fake_urlopen)
    edits = junior._openai_edits(
        {"title": "Junior Data Engineer", "description": JD},
        ["Name", "email", "PROFESSIONAL SUMMARY", "Built SQL pipelines."],
        [(3, "Built SQL pipelines.")]
    )
    assert edits[0]["index"] == 3
    assert request_bodies[0]["text"]["format"]["type"] == "json_object"
    assert request_bodies[0]["reasoning"]["effort"] == "medium"
    assert request_bodies[0]["service_tier"] == "default"
    assert "source_resume_paragraphs" in request_bodies[0]["input"]


def test_junior_pipeline_preserves_actual_generator_error(monkeypatch, junior_workspace):
    from app import junior_shared_pipeline
    from app import junior_job_descriptions as junior
    import json
    junior.set_master_docx(master_docx())
    queued=junior.add_description(junior.JuniorDescription(description=JD))
    def broken(*args, **kwargs):
        raise RuntimeError("Resume API returned empty text")
    monkeypatch.setattr(junior,"_make_resume",broken)
    key=queued["key"]
    report=junior_workspace/"r.json"
    report.write_text(json.dumps({"results":[{
        "action":"FINAL_JD_VERIFIED",
        "job":{"external_id":key,"company":queued["company"],
            "title":queued["title"],"description":JD,
            "resume_profile":"junior_data_engineer",
            "master_sha256":queued["master_sha256"]},
        "eligibility":{"eligible":True}
    }]}),encoding="utf-8")
    result=junior_shared_pipeline.prepare(str(report),str(junior_workspace/"manifest.json"))[0]
    assert result["next_action"]=="HOLD_RESUME_ERROR"
    assert "Resume API returned empty text" in result["ats_audit"]["error"]
    assert result["generation_attempts"]==2


def test_junior_diagnostics_reports_actual_failures_and_dependencies(junior_workspace, monkeypatch):
    junior.set_master_docx(master_docx())
    row = junior.add_description(junior.JuniorDescription(description=JD))
    with junior.LOCK:
        state = junior._state()
        state["jobs"][row["key"]]["status"] = "HOLD_RESUME_ERROR"
        state["jobs"][row["key"]]["error"] = "PDF rendering failed: LibreOffice is missing"
        junior._save(state)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("RESUME_LLM_API_KEY", raising=False)
    monkeypatch.setattr(junior, "_find_office", lambda: None)
    report = junior.diagnostics()
    assert report["master_present"] is True
    assert report["resume_api_key_present"] is False
    assert report["pdf_renderer_available"] is False
    assert report["error_count"] == 1
    assert "LibreOffice is missing" in report["recent_failures"][0]["error"]
    assert "Check generation status" in junior.PAGE


def test_junior_restart_requeues_interrupted_jobs(junior_workspace, monkeypatch):
    junior.set_master_docx(master_docx())
    row = junior.add_description(junior.JuniorDescription(description=JD))
    keys = []
    monkeypatch.setattr(junior, "process_description", lambda k: keys.append(k))
    class ImmediateThread:
        def __init__(self, *, target, **kwargs): self.target = target
        def start(self): self.target()
    monkeypatch.setattr(junior.threading, "Thread", ImmediateThread)
    junior.recover_interrupted()
    assert row["key"] in keys


def test_pdf_seed_preserves_distinct_employers_and_project_titles():
    from app.junior_seed import from_pdf_text
    text = (
        "Hemanth Chowdary Kavula\nData Engineer\n"
        "PROFESSIONAL SUMMARY\n"
        "Data Engineer with hands-on experience supporting ETL processes and SQL reports.\n"
        "TECHNICAL SKILLS\nProgramming Languages: Python, SQL\n"
        "PROFESSIONAL EXPERIENCE\n"
        "Fidelity Investments | Jersey City, NJ Jan 2026 – Present\nData Engineer\n"
        "• Built PySpark datasets for downstream analytics and reporting.\n"
        "Mastercard | San Francisco, CA May 2025 – Sep 2025\nData Engineer Intern\n"
        "• Created SQL queries for reporting and quality validation.\n"
        "Arshil Digital Private Limited | Hyderabad, India April 2023 – Nov 2023\n"
        "Junior Developer Intern\n"
        "• Automated routine file processing with Python.\n"
        "PROJECTS\n"
        "Customer Lifetime Value (CLV) & Churn Prediction | GitHub\n"
        "• Developed a MySQL star schema.\n"
        "Technologies: Python, MySQL, SQL\n"
        "Pizza Sales Analysis | GitHub\n"
        "• Used window functions to analyze trends.\n"
        "Technologies: MySQL, SQL, CTEs\n"
        "Personal Portfolio Website | GitHub | Live Site\n"
        "• Built a responsive portfolio.\n"
        "Technologies: React, JavaScript\n"
        "EDUCATION\nMaster of Science in Computer Science\nRowan University\n"
    )
    doc = Document(io.BytesIO(from_pdf_text(text)))
    lines = [p.text for p in doc.paragraphs]
    assert any(x.startswith("Mastercard |") for x in lines)
    assert any(x.startswith("Arshil Digital Private Limited |") for x in lines)
    assert any(x.startswith("Pizza Sales Analysis | GitHub") for x in lines)
    assert any(x.startswith("Personal Portfolio Website | GitHub") for x in lines)
    assert all("Mastercard |" not in p.text and "Arshil Digital" not in p.text
               for p in doc.paragraphs
               if "list" in (p.style.name or "").lower())
    assert all("Pizza Sales Analysis" not in line and "Personal Portfolio Website" not in line
               for line in lines if line.startswith("Technologies:"))


def test_repair_corrupted_pdf_base_without_requesting_resume_again(junior_workspace, monkeypatch):
    from app.junior_seed import from_pdf_text
    monkeypatch.setenv("JUNIOR_BASE_RESUME_TEXT",
        "Hemanth Chowdary Kavula\nData Engineer\n"
        "PROFESSIONAL SUMMARY\n"
        "Data Engineer with hands-on experience building SQL reports and Python jobs.\n"
        "TECHNICAL SKILLS\nProgramming Languages: Python, SQL\n"
        "PROFESSIONAL EXPERIENCE\nFidelity Investments | NJ Jan 2026\n"
        "Data Engineer\n• Built data pipelines using PySpark.\n"
        "Mastercard | CA May 2025\nData Engineer Intern\n"
        "• Developed SQL data transformations.\n"
        "Arshil Digital Private Limited | India Nov 2023\n"
        "Junior Developer Intern\n• Maintained Python applications.\n"
        "PROJECTS\nPizza Sales Analysis | GitHub\n"
        "• Built SQL reports.\nTechnologies: Python, SQL\n"
        "EDUCATION\nMaster of Science in Computer Science\nRowan University\n"
    )
    # Emulate the v1 output with an employer heading swallowed by a bullet.
    damaged = Document()
    damaged.add_paragraph("Hemanth Chowdary Kavula")
    damaged.add_paragraph("Data Engineer")
    damaged.add_paragraph("PROFESSIONAL SUMMARY")
    damaged.add_paragraph("Fidelity Investments")
    damaged.add_paragraph("Built pipelines. Mastercard | CA May 2025", style="List Bullet")
    damaged.add_paragraph("Technologies: Python, SQL Pizza Sales Analysis | GitHub")
    junior.MASTER_PATH.parent.mkdir(parents=True, exist_ok=True)
    damaged.save(junior.MASTER_PATH)
    old_hash = junior._master_hash.__globals__["hashlib"].sha256(
        junior.MASTER_PATH.read_bytes()).hexdigest()
    junior._ensure_master()
    assert junior._master_hash() != old_hash
    assert (junior_workspace / "master_before_pdf_parser_repair.docx").exists()
    repaired = Document(junior.MASTER_PATH)
    assert any(p.text.startswith("Mastercard |") for p in repaired.paragraphs)
    assert not junior._is_corrupted_pdf_reconstruction(junior.MASTER_PATH)


def test_junior_shared_word_format_and_company_filename(junior_workspace, monkeypatch):
    """Junior source must adopt paste-JD typography, not senior employers."""
    from app.junior_seed import from_pdf_text
    from app.junior_format import validate_junior_format, STYLE_MARKER, DATE_RE
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    assert DATE_RE.match("Mastercard | San Francisco, CA    May 2025 – Sep 2025")
    sample = (
        "Hemanth Chowdary Kavula\nData Engineer\n"
        "user@example.com | linkedin.com/in/junior-user\n"
        "PROFESSIONAL SUMMARY\n"
        "Data Engineer with hands-on experience developing SQL Python and PySpark pipelines for reporting.\n"
        "TECHNICAL SKILLS\nProgramming Languages: Python, SQL\n"
        "PROFESSIONAL EXPERIENCE\n"
        "Fidelity Investments | Jersey City, NJ        Jan 2026 – Present\n"
        "Data Engineer\n"
        "• Built Python ETL pipelines for financial reporting.\n"
        "Mastercard | San Francisco, CA        May 2025 – Sep 2025\n"
        "Data Engineer Intern\n"
        "• Implemented SQL transformations for reporting.\n"
        "Arshil Digital Private Limited | Hyderabad, India        April 2023 – Nov 2023\n"
        "Junior Developer Intern\n"
        "• Automated Python validation scripts.\n"
        "PROJECTS\nPizza Sales Analysis | GitHub\n"
        "• Wrote 14 SQL queries for sales analysis.\n"
        "Technologies: Python, SQL\nEDUCATION\n"
        "Master of Science in Computer Science        Jan 2024 – Dec 2025\n"
        "Rowan University | Glassboro, NJ\n"
    )
    docx_bytes=from_pdf_text(sample)
    junior.MASTER_PATH.parent.mkdir(parents=True, exist_ok=True)
    junior.MASTER_PATH.write_bytes(docx_bytes)
    doc=Document(junior.MASTER_PATH)
    assert doc.core_properties.keywords==STYLE_MARKER
    assert doc.paragraphs[0].alignment==WD_ALIGN_PARAGRAPH.CENTER
    assert doc.paragraphs[1].alignment==WD_ALIGN_PARAGRAPH.CENTER
    assert doc.paragraphs[2].alignment==WD_ALIGN_PARAGRAPH.CENTER
    assert doc.paragraphs[0].runs[0].font.size.pt==15
    assert not any(p.text.startswith("Environment:") for p in doc.paragraphs)
    assert any(p._p.xpath("./w:pPr/w:pBdr/w:bottom") for p in doc.paragraphs
               if p.text=="PROFESSIONAL EXPERIENCE")
    # The reference PDF is layout-only: no senior Cigna/Target experience.
    all_text="\\n".join(p.text for p in doc.paragraphs)
    assert "Fidelity Investments" in all_text
    assert "Mastercard" in all_text
    assert "Arshil Digital" in all_text
    assert "Cigna Healthcare" not in all_text
    assert "Target Corporation" not in all_text
    assert validate_junior_format(junior.MASTER_PATH)["passed"]
    assert any(r.bold and r.text == "Python" for p in doc.paragraphs for r in p.runs)
    assert any("\t" in p.text for p in doc.paragraphs if p.text.startswith("Fidelity Investments"))
    submitted=junior.add_description(junior.JuniorDescription(
        company="Example Company", title="Junior Data Engineer", description=JD))
    monkeypatch.setattr(junior, "_openai_edits", lambda *a: [{"index": 4,
                          "text": "Data Engineer with hands-on experience developing Python SQL and PySpark pipelines for reliable reporting."}])
    monkeypatch.setattr(junior, "_find_office", lambda: "/mock/soffice")
    monkeypatch.setattr(junior, "_native_convert", lambda docx, pdf: (Path(pdf).write_bytes(b"%PDF"+"test".encode()*100) and True, "ok"))
    monkeypatch.setattr(junior, "PdfReader", lambda _: type("Reader",(),{"pages":[
        type("Page",(),{"extract_text":lambda _: "Hemanth Chowdary Kavula " + "resume data "*50})(),
        type("Page",(),{"extract_text":lambda _: "Projects and education " *25})()]})())
    paths=junior._make_resume({"key":submitted["key"], "company":"Example Company",
                             "title":"Junior Data Engineer","description":JD},docx_bytes)
    assert Path(paths[0]).name=="Hemanth_Kavula_Example_Junior_Data_Engineer.docx"
    assert Path(paths[1]).name=="Hemanth_Kavula_Example_Junior_Data_Engineer.pdf"
    assert paths[-1]==2


def test_ready_old_format_is_queued_for_reformatting_not_lost(junior_workspace):
    """Existing successful older PDFs must offer Retry without a new JD upload."""
    from fastapi import BackgroundTasks
    from app.junior_format import STYLE_MARKER
    junior.set_master_docx(master_docx())
    submitted=junior.add_description(junior.JuniorDescription(
        description=JD,company="Existing Employer",title="Junior Data Engineer"))
    with junior.LOCK:
        state=junior._state()
        row=state["jobs"][submitted["key"]]
        row["status"]="RESUME_READY"
        row["resume_path"]="/old/Junior_Data_Engineer_Tailored.docx"
        row["pdf_path"]="/old/Junior_Data_Engineer_Tailored.pdf"
        junior._save(state)
    current=junior.list_jobs()["jobs"][0]
    assert current["status"]=="HOLD_FORMAT_UPDATE"
    assert "Click Retry" in current["error"]
    assert junior._state()["jobs"][submitted["key"]]["description"]==JD
    actions=BackgroundTasks()
    result=junior.retry(submitted["key"],actions)
    assert result["queued"] is True
    assert junior._state()["jobs"][submitted["key"]]["status"]=="QUEUED"
    assert junior._state()["jobs"][submitted["key"]]["master_sha256"]==submitted["master_sha256"]


def test_v2_junior_generated_style_is_migrated_without_losing_saved_jd(junior_workspace, monkeypatch):
    from app.junior_seed import from_pdf_text
    from app.junior_format import STYLE_MARKER
    import hashlib
    source=(
        "Hemanth Chowdary Kavula\\nData Engineer\\n"
        "PROFESSIONAL SUMMARY\\nData Engineer with Python and SQL pipelines.\\n"
        "TECHNICAL SKILLS\\nProgramming Languages: Python, SQL\\n"
        "PROFESSIONAL EXPERIENCE\\n"
        "Fidelity Investments | NJ        Jan 2026 – Present\\nData Engineer\\n"
        "• Built SQL data reports.\\n"
        "Mastercard | CA        May 2025 – Sep 2025\\nData Engineer Intern\\n"
        "• Developed Python processing scripts.\\n"
        "Arshil Digital Private Limited | India        April 2023 – Nov 2023\\n"
        "Junior Developer Intern\\n• Wrote SQL queries.\\n"
        "PROJECTS\\nPizza Sales Analysis | GitHub\\n"
        "• Used SQL to analyze orders.\\nTechnologies: SQL\\n"
        "EDUCATION\\nMaster of Science in Computer Science\\nRowan University\\n"
    )
    monkeypatch.setenv("JUNIOR_BASE_RESUME_TEXT",source)
    old=Document()
    old.add_paragraph("Hemanth Chowdary Kavula")
    old.add_paragraph("Data Engineer")
    old.add_paragraph("PROFESSIONAL SUMMARY")
    old.add_paragraph("Data Engineer with Python and SQL pipelines.")
    old.core_properties.keywords="junior_shared_word_format_v2"
    junior.MASTER_PATH.parent.mkdir(parents=True,exist_ok=True)
    old.save(junior.MASTER_PATH)
    old_sha=hashlib.sha256(junior.MASTER_PATH.read_bytes()).hexdigest()
    row={
        "key":"junior-jd-123", "company":"Existing Employer",
        "title":"Junior Data Engineer", "description":JD,
        "master_sha256":old_sha, "status":"HOLD_RESUME_ERROR",
        "application_status":"NOT_STARTED", "created_at":"2026-12-03T10:00:00Z",
        "updated_at":"2026-12-03T10:00:00Z",
    }
    junior._save({"jobs":{row["key"]:row},"version":1})
    junior._ensure_master()
    state=junior._state()["jobs"][row["key"]]
    assert state["description"]==JD
    assert state["master_sha256"]==junior._master_hash()
    assert state["base_resume_parser_repaired"]
    assert Document(junior.MASTER_PATH).core_properties.keywords==STYLE_MARKER


def test_source_pdf_links_are_clickable_without_environment_footers(monkeypatch, tmp_path):
    """Source-junior URLs, not senior reference URLs, are PDF export inputs."""
    import io, json
    from docx import Document
    from app.junior_seed import from_pdf_text
    from app.junior_links import inspect_hyperlink_relationships
    source=(
        "Hemanth Chowdary Kavula\nData Engineer\n"
        "person@example.test | linkedin.com/in/realjunior | mysite.example\n"
        "PROFESSIONAL SUMMARY\n"
        "Data Engineer using Python and SQL for reporting and data workflows.\n"
        "TECHNICAL SKILLS\nProgramming Languages: Python, SQL\n"
        "PROFESSIONAL EXPERIENCE\n"
        "Fidelity Investments | NJ          Jan 2026 – Present\nData Engineer\n"
        "• Built Python and SQL pipelines for internal reports.\n"
        "Mastercard | CA          May 2025 – Sep 2025\nData Engineer Intern\n"
        "• Supported SQL reporting work and Python validation scripts.\n"
        "Arshil Digital Private Limited | India          April 2023 – Nov 2023\n"
        "Junior Developer Intern\n• Wrote Python scripts for data cleaning.\n"
        "PROJECTS\n"
        "Customer Lifetime Value (CLV) & Churn Prediction | GitHub\n"
        "• Built a SQL star schema.\nTechnologies: Python, SQL\n"
        "Pizza Sales Analysis | GitHub\n"
        "• Developed SQL queries.\nTechnologies: SQL\n"
        "Personal Portfolio Website | GitHub | Live Site\n"
        "• Built a web portfolio.\nTechnologies: JavaScript\n"
        "EDUCATION\nMaster of Science in Computer Science\nRowan University\n"
        "PUBLICATIONS\nAge and Gender Prediction using Gated Residual Attention Network | View Publication\n"
        "CERTIFICATIONS\nSQL (Advanced) Skill Certification — HackerRank | Verify\n"
        "AWS Academy Cloud Foundations — AWS Academy | Verify\n"
        "Foundations: Data, Data, Everywhere — Google / Coursera | Verify\n"
    )
    # The displayed profile labels must come from the source resume.
    monkeypatch.setenv("JUNIOR_BASE_RESUME_LINKS_JSON",json.dumps({
        "email":"mailto:person@example.test",
        "linkedin":"https://linkedin.example.com/in/realjunior",
        "website":"https://mysite.example/",
        "clv_github":"https://github.com/test-user/clv",
        "pizza_github":"https://github.com/test-user/pizza",
        "portfolio_github":"https://github.com/test-user/portfolio",
        "portfolio_live":"https://mysite.example/",
        "publication":"https://ieeexplore.ieee.org/document/10169205",
        "cert_sql":"https://mysite.example/certificates/sql.pdf",
        "cert_aws":"https://mysite.example/certificates/aws.pdf",
        "cert_coursera":"https://mysite.example/certificates/coursera.pdf",
    }))
    doc=Document(io.BytesIO(from_pdf_text(source)))
    output=tmp_path/"junior.docx"
    doc.save(output)
    status=inspect_hyperlink_relationships(output)
    assert status["count"]>=7
    assert status["has_projects"]
    assert status["has_certifications"]
    visible="\n".join(p.text for p in doc.paragraphs)
    assert "Environment:" not in visible
    assert "Cigna Healthcare" not in visible and "Target Corporation" not in visible
    assert "Pizza Sales Analysis" in visible


def test_optimizer_revises_only_supported_missing_terms(junior_workspace, monkeypatch):
    from app import junior_shared_pipeline as pipeline
    import json
    junior.set_master_docx(master_docx())
    row=junior.add_description(junior.JuniorDescription(description=JD, company="Example"))
    raw={"external_id":row["key"],"company":row["company"],"title":row["title"],
         "description":JD,"resume_profile":"junior_data_engineer",
         "master_sha256":row["master_sha256"]}
    report=junior_workspace/"optimization_input.json"
    report.write_text(json.dumps({"results":[{"action":"FINAL_JD_VERIFIED","job":raw}]}))
    calls=[]
    def fake_generate(item, base, feedback=None):
        calls.append(feedback)
        folder=junior_workspace/"drafts"
        folder.mkdir(exist_ok=True)
        docx=folder/"generated.docx"
        pdf=folder/"generated.pdf"
        docx.write_bytes(b"draft_"+str(len(calls)).encode())
        pdf.write_bytes(b"pdf_"+str(len(calls)).encode())
        return str(docx),str(pdf),len(calls),2
    def audit(*a,**k):
        n=len(calls)
        return {"passed":True,"strict_audit_passed":n==2,
                "internal_ats_score":80 if n==1 else 96,
                "quality_gates":{"artifact_validation":True},
                "source_resume_preserved":True,
                "missing_jd_keywords":["SQL"] if n==1 else [],
                "unsupported_jd_requirements":["REST API"],
                "source_supported_requirements":["SQL","Python"]}
    monkeypatch.setattr(junior,"_make_resume",fake_generate)
    monkeypatch.setattr(pipeline,"audit_junior_resume",audit)
    result=pipeline.prepare(str(report),str(junior_workspace/"manifest.json"))[0]
    assert len(calls)==2
    assert calls[0] is None
    assert calls[1]["missing_source_supported_terms"]==["SQL"]
    assert calls[1]["unsupported_requirements_do_not_claim"]==["REST API"]
    assert result["ats_audit"]["internal_ats_score"]==96
    assert result["ats_audit"]["target_reached"] is True
    assert result["generation_attempts"]==2
    assert Path(result["pdf_path"]).read_bytes()==b"pdf_2"


def test_optimizer_discloses_unachievable_95_and_stops(junior_workspace, monkeypatch):
    from app import junior_shared_pipeline as pipeline
    import json
    junior.set_master_docx(master_docx())
    row=junior.add_description(junior.JuniorDescription(description=JD, company="Example"))
    raw={"external_id":row["key"],"company":row["company"],"title":row["title"],
         "description":JD,"resume_profile":"junior_data_engineer",
         "master_sha256":row["master_sha256"]}
    report=junior_workspace/"no_supported_gaps_input.json"
    report.write_text(json.dumps({"results":[{"action":"FINAL_JD_VERIFIED","job":raw}]}))
    calls=[]
    def fake_generate(item, base, feedback=None):
        calls.append(feedback)
        folder=junior_workspace/"drafts"
        folder.mkdir(exist_ok=True)
        docx=folder/"generated.docx"
        pdf=folder/"generated.pdf"
        docx.write_bytes(b"valid_docx")
        pdf.write_bytes(b"valid_pdf")
        return str(docx),str(pdf),1,2
    def audit(*a,**k):
        return {"passed":True,"strict_audit_passed":False,
                "internal_ats_score":79,"quality_gates":{"artifact_validation":True},
                "source_resume_preserved":True,"missing_jd_keywords":[],
                "unsupported_jd_requirements":["RBAC","API Gateway"],
                "source_supported_requirements":["SQL","Python"]}
    monkeypatch.setattr(junior,"_make_resume",fake_generate)
    monkeypatch.setattr(pipeline,"audit_junior_resume",audit)
    result=pipeline.prepare(str(report),str(junior_workspace/"manifest.json"))[0]
    assert len(calls)==1
    assert result["next_action"]=="READY_TO_APPLY"
    assert result["ats_audit"]["internal_ats_score"]==79
    assert result["ats_audit"]["target_reached"] is False
    assert "RBAC" in result["ats_audit"]["remaining_gaps"]
    assert "95 not achieved" in result["ats_audit"]["actionable_guidance"]


def test_evidence_matrix_requires_real_project_or_employer_bullets(tmp_path):
    from docx import Document
    from app.junior_evidence_matrix import evidence_matrix
    source=Document()
    for row in [
        "Junior Candidate", "Data Engineer", "PROFESSIONAL SUMMARY",
        "Python, SQL, REST APIs, RBAC, Kubernetes, SQLDBM",
        "TECHNICAL SKILLS", "Cloud: AWS Glue, Snowflake, Airflow, Docker, Terraform",
        "PROFESSIONAL EXPERIENCE",
        "Employer One | NJ  Jan 2026 – Present",
        "Data Engineer",
        "Built AWS Glue ETL pipelines using Python and SQL for finance reporting.",
        "Developed SQL transformations in Snowflake for reporting.",
        "Monitored pipeline failures and investigated execution logs.",
        "PROJECTS",
        "Analytics project",
        "Designed a MySQL star schema with fact and dimension tables.",
        "EDUCATION", "Master of Science in Computer Science",
    ]:
        source.add_paragraph(row)
    src=tmp_path/"source.docx"
    source.save(src)
    output=Document(src)
    # Only a skill-list edit: should NOT count as hands-on proof.
    output.paragraphs[5].text = "Cloud: AWS Glue, Snowflake, Airflow, Docker, Terraform, REST API, RBAC"
    out=tmp_path/"output.docx"
    output.save(out)
    jd=("Design cloud ETL data pipelines, develop SQL transformations and "
        "dimensional models, use CI/CD deployment automation and REST APIs, "
        "RBAC access governance, monitoring, Docker and workflow orchestration.")
    matrix=evidence_matrix(jd,src,out)
    result={item["requirement"]:item for item in matrix["requirements"]}
    assert result["cloud_etl"]["source_status"]=="demonstrated"
    assert result["sql_transformations"]["source_status"]=="demonstrated"
    assert result["warehouse"]["source_status"]=="demonstrated" if "warehouse" in result else True
    assert result["dimensional_modeling"]["source_status"]=="demonstrated"
    assert result["monitoring_incidents"]["source_status"]=="demonstrated"
    assert result["deployment_automation"]["source_status"]!="demonstrated"
    assert result["rest_integrations"]["source_status"]!="demonstrated"
    assert result["data_security_access"]["source_status"]!="demonstrated"
    assert result["serverless_containers"]["source_status"]!="demonstrated"
    assert "rest_integrations" in matrix["experience_not_demonstrated_in_base"]


def test_evidence_matrix_reports_only_real_underemphasis(tmp_path):
    from docx import Document
    from app.junior_evidence_matrix import evidence_matrix
    source=Document()
    for row in [
        "Candidate", "Data Engineer", "TECHNICAL SKILLS",
        "Python, SQL, ETL", "PROFESSIONAL EXPERIENCE",
        "Employer One | NJ  Jan 2026 – Present", "Data Engineer",
        "Built cloud ETL pipelines using Python.",
        "Developed SQL queries for data transformations and aggregation.",
        "EDUCATION", "Master of Science",
    ]:
        source.add_paragraph(row)
    src=tmp_path/"source.docx"
    source.save(src)
    result=Document(src)
    result.paragraphs[8].text="Worked on data reports."
    out=tmp_path/"output.docx"
    result.save(out)
    matrix=evidence_matrix("Python cloud pipeline development and SQL transformations",src,out)
    assert "sql_transformations" in matrix["supported_experience_underemphasized"]
    assert "cloud_etl" not in matrix["supported_experience_underemphasized"]


def test_junior_dashboard_shows_estimated_ats_and_evidence_gaps():
    from app.junior_job_descriptions import PAGE
    from app.pasted_job_descriptions import PAGE as senior
    assert "Estimated ATS " in PAGE
    assert "Target 95/100" in PAGE
    assert "Target not reached" in PAGE
    assert "JD gaps: " in PAGE
    assert "Estimated ATS " not in senior
    assert "/api/junior-jds" in PAGE
    assert "/api/pasted-jds" not in PAGE
