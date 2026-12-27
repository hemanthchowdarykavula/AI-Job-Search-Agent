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
from app.profile2_resume import prepare_profile2_resume, _validate_rewrite
from app.profile2_job_resolution import resolve, requeue_verified_repairs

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

def generated():
    return {"summary":"Senior Data Engineer with 6+ years of experience in Python and SQL.",
            "experience":[{"bullets":["Built pipelines with Python and SQL."]},
                          {"bullets":["Built healthcare reporting pipelines with SQL."]},
                          {"bullets":["Built financial data pipelines using Python."]}]}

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
                with patch.object(manual,"fetch_manual_job",return_value=raw), patch("app.profile2_resume._llm_full_resume",return_value=(*_validate_rewrite(fixture(),generated()),1)):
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


    def test_real_rewrite_required_and_immutable(self):
        valid = _validate_rewrite(fixture(), generated())
        self.assertIsNotNone(valid)
        bad = generated()
        bad["experience"][0]["bullets"][0] = "Managed a team of Python and SQL engineers."
        self.assertIsNone(_validate_rewrite(fixture(), bad))
        base = fixture()
        raw = {"external_id":"manual:fixture","company":"Example Employer","title":"Data Engineer",
               "description":"Required Python and SQL", "description_complete":True}
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{"PROFILE2_BASE_RESUME_JSON":json.dumps(base)}):
            with patch("app.profile2_resume._llm_full_resume",return_value=None):
                result=prepare_profile2_resume(raw,Path(folder))
                self.assertEqual(result["next_action"],"HOLD_RESUME_TAILORING")
                self.assertNotIn("pdf_path",result)
            raw["description_complete"]=False
            result=prepare_profile2_resume(raw,Path(folder))
            self.assertEqual(result["next_action"],"HOLD_INCOMPLETE_JD")
            self.assertNotIn("pdf_path",result)

    def test_meta_exact_application_and_repair(self):
        url="https://www.metacareers.com/profile/job_details/123456/"
        apply="https://www.metacareers.com/profile/create_application/123456/"
        override={"123456":{"title":"Data Engineer","description":"Verified full JD example",
                            "location":"Example City","application_url":apply}}
        with patch.dict(os.environ,{"PROFILE2_VERIFIED_JOB_OVERRIDES_JSON":json.dumps(override)}):
            with patch.object(manual,"fetch_manual_job",side_effect=AssertionError("wrong generic resolver")):
                raw=resolve(url,manual)
                self.assertEqual(raw["url"],apply)
                self.assertEqual(raw["job_detail_url"],url)
                self.assertEqual(raw["ats_label"],"Meta Careers")
                self.assertTrue(raw["description_complete"])
            with tempfile.TemporaryDirectory() as folder, patch.object(manual,"STATE_DIR",Path(folder)):
                added=manual.as_profile2(manual.add_links,[url])
                key=added[0]["key"]
                state=manual.as_profile2(manual._load_state)
                state["jobs"][key].update(status="READY_TO_APPLY",pdf_path="old.pdf",description_complete=False)
                manual.as_profile2(manual._save_state,state)
                manual.as_profile2(requeue_verified_repairs,manual)
                repaired=manual.as_profile2(manual._load_state)["jobs"][key]
                self.assertEqual(repaired["status"],"PENDING")
                self.assertIsNone(repaired["pdf_path"])
                self.assertEqual(repaired["profile2_workflow_version"],3)

    def test_partial_jd_is_held_not_rendered(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(manual,"STATE_DIR",Path(folder)):
            url="https://example.com/job/123"
            key=manual.as_profile2(manual.add_links,[url])[0]["key"]
            raw={"external_id":key,"url":url,"company":"Example Employer","company_key":"Example Employer",
                 "title":"Data Engineer","description":"Partial JD with some requirements.",
                 "description_usable":True,"description_complete":False,"company_verified":True,"title_verified":True}
            with patch.object(manual,"fetch_manual_job",return_value=raw), patch("app.profile2_resume.prepare_profile2_resume") as writer:
                r=manual.as_profile2(manual.process_job,key)
                self.assertEqual(r["status"],"HOLD_INCOMPLETE_JD")
                writer.assert_not_called()
                self.assertFalse(r["resume_available"])


    def test_alternative_requirements_scored_once(self):
        url="https://www.metacareers.com/profile/job_details/123456/"
        override={"123456":{"title":"Data Engineer","application_url":"https://www.metacareers.com/profile/create_application/123456/",
                            "description":"Experience Python or Java; SQL; team management.",
                            "coverage_requirements":[
                                {"label":"Python or Java","matches":["Python","Java"]},
                                {"label":"SQL","matches":["SQL"]},
                                {"label":"Team management","matches":["team management"]}]}}
        env={"PROFILE2_VERIFIED_JOB_OVERRIDES_JSON":json.dumps(override),
             "PROFILE2_BASE_RESUME_JSON":json.dumps(fixture())}
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,env):
            result=prepare_profile2_resume(resolve(url,manual),Path(folder),use_llm=False)
            self.assertEqual(result["ats_audit"]["keyword_coverage"],67)
            self.assertEqual(result["ats_audit"]["missing_jd_keywords"],["Team management"])
            self.assertIsNotNone(result["ats_audit"]["internal_ats_score"])
