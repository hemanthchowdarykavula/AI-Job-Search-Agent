"""Profile 2 never uses the original candidate, queue or resume paths."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import manual_job_links as manual
from app.dashboard import app
from app.profile2_resume import prepare_profile2_resume

def fixture():
    return {
        "name":"EXAMPLE CANDIDATE","headline":"Senior Data Engineer",
        "contact_line":"example@example.com | +1 (555) 010-0100 | Example City | LinkedIn",
        "links":["mailto:example@example.com","https://www.linkedin.com/in/example-profile",
                 "https://ieeexplore.ieee.org/document/123"],
        "summary":"Senior Data Engineer with 6+ years of experience. Proficient in Python and SQL.",
        "skills":{"Programming":["Python","SQL","Spark"]},
        "experience":[{"company":"Example Retail","location":"Example City, USA","title":"Senior Data Engineer",
                       "dates":"Aug 2024 – Present","bullets":["Developed Python and SQL pipelines."],
                       "environment":"Python, SQL"},
                      {"company":"Example Healthcare","location":"Example City, India","title":"Data Engineer",
                       "dates":"Mar 2021 – Jul 2023","bullets":["Built SQL pipelines for healthcare reporting."],
                       "environment":"SQL"},
                      {"company":"Example Finance","location":"Example City, India","title":"Data Engineer",
                       "dates":"Jan 2020 – Mar 2021","bullets":["Developed financial data pipelines using Python."],
                       "environment":"Python"}],
        "certifications":["Example certification"],
        "publication":"IEEE Xplore Research Publication | Document No. 123 | View Publication",
        "education":{"institution":"Example University","dates":"Aug 2023 – May 2025","degree":"Master of Science"},
    }

class Profile2Tests(unittest.TestCase):
    def test_pdf_personal_facts_and_missing_keywords(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{"PROFILE2_BASE_RESUME_JSON":json.dumps(fixture())}):
            raw={"external_id":"manual:fixture","company":"Example Employer","title":"Data Engineer",
                 "description":"Required Python, SQL, Kubernetes and experience building ETL pipelines.",
                 "description_complete":True}
            result=prepare_profile2_resume(raw,Path(folder),use_llm=False)
            self.assertEqual(result["next_action"],"READY_TO_APPLY")
            self.assertEqual(result["artifact_validation"]["page_count"],2)
            self.assertIn("Kubernetes",result["ats_audit"]["missing_jd_keywords"])
            self.assertLess(result["ats_audit"]["keyword_coverage"],95)
            self.assertTrue(Path(result["pdf_path"]).is_file())

    def test_auth_and_queue_isolation(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            original=root/"manual_job_links"
            env={"PROFILE2_BASE_RESUME_JSON":json.dumps(fixture()),"PASTED_JD_ACCESS_TOKEN":"test-token"}
            url="https://jobs.example.com/job/123"
            key=manual._key_for_url(url)
            auth=("admin","test-token")
            with patch.dict(os.environ,env), patch.multiple(manual,STATE_DIR=root,MANUAL_DIR=original,
                    STATE_FILE=original/"manual_jobs.json",WORK_DIR=original/"work",ARTIFACT_DIR=original/"resumes"):
                original_jobs=manual.add_links([url])
                c=TestClient(app)
                self.assertEqual(c.get("/profile-2/api/manual-links").status_code,401)
                self.assertEqual(c.get("/profile-2/manual-links",auth=auth).status_code,200)
                raw={"external_id":key,"url":url,"company":"Example Employer","company_key":"Example Employer",
                     "title":"Data Engineer","description":"Required Python, SQL and Spark experience to develop ETL pipelines.",
                     "description_usable":True,"description_complete":True,"company_verified":True,"title_verified":True}
                with patch.object(manual,"fetch_manual_job",return_value=raw), patch("app.profile2_resume._llm_current_bullets",return_value=None):
                    r=c.post("/profile-2/api/manual-links",json={"links":[url]},auth=auth)
                    self.assertEqual(r.status_code,200,r.text)
                listing=c.get("/profile-2/api/manual-links",auth=auth).json()
                self.assertEqual(listing["counts"]["ready"],1)
                row=listing["jobs"][0]
                self.assertTrue(row["resume_url"].startswith("/profile-2/"))
                self.assertEqual(c.get(row["resume_url"]).status_code,401)
                self.assertEqual(c.get(row["resume_url"],auth=auth).status_code,200)
                self.assertEqual(c.get("/manual-resume/"+key).status_code,404)
                self.assertEqual(manual.list_jobs(),original_jobs)
                self.assertEqual(c.post("/profile-2/api/manual-links/"+key+"/confirm-submitted",auth=auth).status_code,200)
                self.assertEqual(c.get("/profile-2/api/manual-links",auth=auth).json()["counts"]["applied"],1)
                self.assertEqual(c.delete("/profile-2/api/manual-links/"+key,auth=auth).status_code,200)
                self.assertEqual(c.get(row["resume_url"],auth=auth).status_code,404)
                self.assertEqual(manual.list_jobs(),original_jobs)
