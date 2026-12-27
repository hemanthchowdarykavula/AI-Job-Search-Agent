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

    def test_unsafe_summary_does_not_discard_valid_tailored_experience(self):
        base=fixture()
        result=generated()
        result["summary"]="Engineering Manager with 25 years of direct reports."
        accepted=_validate_rewrite(base,result)
        self.assertIsNotNone(accepted)
        self.assertEqual(accepted[0],base["summary"])
        self.assertNotEqual(accepted[1][0],base["experience"][0]["bullets"])
        result["experience"][0]["bullets"]=base["experience"][0]["bullets"]
        self.assertIsNone(_validate_rewrite(base,result))

    def test_shared_production_model_uses_only_profile2_master(self):
        from app.profile2_resume import _llm_full_resume
        from app import llm_resume_writer as writer
        raw={"company":"Example Employer","title":"Data Engineer",
             "description":"Required Python, SQL and ETL experience.","description_complete":True}
        with patch.dict(os.environ,{"OPENAI_API_KEY":"test-key"}), \
             patch.object(writer,"_read_cache",return_value=None), \
             patch.object(writer,"_write_cache"), \
             patch.object(writer,"_call_responses_api",return_value={"output_text":json.dumps(generated())}) as api:
            result=_llm_full_resume(raw,fixture(),["Python","SQL"])
        self.assertIsNotNone(result)
        self.assertEqual(api.call_count,1)
        self.assertEqual(api.call_args.kwargs["request_kind"],"profile2_shared_production")
        prompt=api.call_args.args[3]
        self.assertEqual([e["company"] for e in prompt["master_resume_technical_baseline"]["experience"]],
                         [e["company"] for e in fixture()["experience"]])
        self.assertEqual(prompt["structure_contract"]["employer_bullet_counts"],
                         {e["company"]:len(e["bullets"]) for e in fixture()["experience"]})
        for name in ("Fidelity Investments","Cigna Healthcare","Target Corporation"):
            self.assertNotIn(name,json.dumps(prompt))

    def test_shared_policy_and_score_preserve_original_defaults(self):
        from app.resume_tailoring_policy import determine_tailoring_policy, RETENTION_FLOORS
        from app.ats_audit import score_resume_content
        from types import SimpleNamespace
        job=SimpleNamespace(description="Required Python and SQL.",title="Data Engineer")
        plan={"target_count":2}
        original=determine_tailoring_policy(job,plan)
        self.assertEqual(original["minimum_master_bullets_retained"],RETENTION_FLOORS[original["mode"]])
        other=determine_tailoring_policy(job,plan,employer_counts={"Retail":8,"Healthcare":7,"Finance":7})
        self.assertEqual(other["mode"],original["mode"])
        self.assertEqual(list(other["minimum_master_bullets_retained"].values()),
                         list(original["minimum_master_bullets_retained"].values()))
        s=score_resume_content(keyword_coverage=100*7/9,experience_coverage=100*6/9,
                               title_alignment=100,section_score=100,bullet_count_score=100,
                               bullets=["Developed Python and SQL pipelines."])
        self.assertEqual(s["compatibility_score"],round((100*7/9)*.60+40))
        self.assertEqual(s["recruiter_fit_score"],round((100*7/9)*.30+(100*6/9)*.35+
                         s["human_quality_score"]*.20+15))
        self.assertEqual(s["internal_ats_score"],round(s["compatibility_score"]*.70+s["human_quality_score"]*.30))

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
                self.assertEqual(repaired["profile2_workflow_version"],6)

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

    def test_score_optimizer_uses_feedback_and_selects_balanced_best(self):
        from app.profile2_resume import _audit_profile
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{"PROFILE2_BASE_RESUME_JSON":json.dumps(fixture())}):
            raw={"external_id":"manual:scoretest","company":"Example Employer","title":"Data Engineer",
                 "description":"Required Python, SQL, experience with ETL.","description_complete":True}
            rewrite=(*_validate_rewrite(fixture(),generated()),1)
            scores=iter([(90,85),(93,89),(94,86)])
            def simulated_audit(*args):
                audit=_audit_profile(*args)
                ats,fit=next(scores)
                audit.update(internal_ats_score=ats,recruiter_fit_score=fit,both_targets_met=False)
                return audit
            with patch("app.profile2_resume._llm_full_resume",return_value=rewrite) as generator, patch("app.profile2_resume._audit_profile",side_effect=simulated_audit):
                result=prepare_profile2_resume(raw,Path(folder))
            self.assertEqual(result["next_action"],"READY_TO_APPLY")
            audit=result["ats_audit"]
            self.assertEqual((audit["internal_ats_score"],audit["recruiter_fit_score"]),(93,89))
            self.assertEqual(audit["generation_attempts"],3)
            self.assertEqual(generator.call_count,3)
            self.assertEqual(generator.call_args_list[1].kwargs["feedback"]["previous_ats_score"],90)
            self.assertEqual(generator.call_args_list[2].kwargs["feedback"]["previous_job_fit_score"],89)
            self.assertTrue(Path(result["pdf_path"]).is_file())
            self.assertEqual(audit["optimization_history"][-1]["status"],"NOT_IMPROVED")

    def test_score_optimizer_does_not_force_95_for_missing_experience(self):
        raw={"external_id":"manual:scoretest","company":"Example Employer","title":"Data Engineer",
             "description":"Required Python, SQL and Kubernetes.","description_complete":True}
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{"PROFILE2_BASE_RESUME_JSON":json.dumps(fixture())}):
            rewrite=(*_validate_rewrite(fixture(),generated()),1)
            with patch("app.profile2_resume._llm_full_resume",return_value=rewrite) as generator:
                result=prepare_profile2_resume(raw,Path(folder))
            audit=result["ats_audit"]
            self.assertLess(audit["internal_ats_score"],95)
            self.assertLess(audit["recruiter_fit_score"],95)
            self.assertIn("Kubernetes",audit["not_documented_in_base"])
            self.assertEqual(audit["optimization_result"],"BEST_VERIFIED_RESUME_BELOW_TARGET")
            self.assertEqual(generator.call_count,3)
            self.assertTrue(Path(result["pdf_path"]).is_file())

    def test_score_optimizer_stops_if_real_targets_are_met(self):
        raw={"external_id":"manual:scoretest","company":"Example Employer","title":"Data Engineer",
             "description":"Requirements: Python and SQL.","description_complete":True}
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{"PROFILE2_BASE_RESUME_JSON":json.dumps(fixture())}):
            rewrite=(*_validate_rewrite(fixture(),generated()),1)
            with patch("app.profile2_resume._llm_full_resume",return_value=rewrite) as generator:
                result=prepare_profile2_resume(raw,Path(folder))
            self.assertTrue(result["ats_audit"]["both_targets_met"])
            self.assertGreaterEqual(result["ats_audit"]["internal_ats_score"],95)
            self.assertGreaterEqual(result["ats_audit"]["recruiter_fit_score"],95)
            self.assertEqual(generator.call_count,1)

    def test_score_migration_requeues_only_unapplied_below_target(self):
        from app.profile2_job_resolution import requeue_score_optimization, VERSION
        with tempfile.TemporaryDirectory() as folder, patch.object(manual,"STATE_DIR",Path(folder)):
            added=manual.as_profile2(manual.add_links,["https://example.com/job/1","https://example.com/job/2","https://example.com/job/3"])
            state=manual.as_profile2(manual._load_state)
            for row in state["jobs"].values():
                row.update(status="READY_TO_APPLY",description="Verified JD",description_complete=True,
                           description_usable=True,pdf_path="previous.pdf",profile2_workflow_version=3,
                           ats_audit={"internal_ats_score":86,"recruiter_fit_score":77})
            state["jobs"][added[1]["key"]]["application_status"]="SUBMITTED_CONFIRMED"
            state["jobs"][added[2]["key"]]["ats_audit"]={"internal_ats_score":96,"recruiter_fit_score":95}
            manual.as_profile2(manual._save_state,state)
            manual.as_profile2(requeue_score_optimization,manual)
            rows=manual.as_profile2(manual._load_state)["jobs"]
            self.assertEqual(rows[added[0]["key"]]["status"],"PENDING")
            self.assertEqual(rows[added[0]["key"]]["pdf_path"],"previous.pdf")
            self.assertEqual(rows[added[0]["key"]]["profile2_workflow_version"],VERSION)
            self.assertEqual(rows[added[1]["key"]]["status"],"READY_TO_APPLY")
            self.assertEqual(rows[added[2]["key"]]["status"],"READY_TO_APPLY")

    def test_optimization_keeps_existing_validated_pdf_if_new_draft_worse(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            with patch.object(manual,"STATE_DIR",root):
                url="https://example.com/jobs/123"
                key=manual.as_profile2(manual.add_links,[url])[0]["key"]
                state=manual.as_profile2(manual._load_state)
                old=root/"old.pdf"; old.write_bytes(b"existing artifact")
                row=state["jobs"][key]
                row.update(status="PENDING",description="Verified complete job description",
                           description_complete=True,description_usable=True,company="Example Employer",
                           title="Data Engineer",company_verified=True,title_verified=True,
                           pdf_path=str(old),resume_path=str(old),profile2_score_optimization=True,
                           ats_audit={"internal_ats_score":91,"recruiter_fit_score":83,"generation_source":"JD_TAILORED_LLM"})
                manual.as_profile2(manual._save_state,state)
                worse={"next_action":"READY_TO_APPLY","pdf_path":"new.pdf","resume_path":"new.pdf",
                       "ats_audit":{"internal_ats_score":92,"recruiter_fit_score":79,
                                    "generation_attempts":3,"optimization_history":[]}}
                with patch("app.profile2_resume.prepare_profile2_resume",return_value=worse):
                    result=manual.as_profile2(manual.process_job,key)
                self.assertEqual(result["status"],"READY_TO_APPLY")
                self.assertEqual(result["pdf_path"],str(old))
                self.assertEqual(result["ats_audit"]["recruiter_fit_score"],83)
                self.assertEqual(result["ats_audit"]["optimization_result"],"PREVIOUS_BEST_RETAINED")
