"""Regression tests for exact job links and misleading talent-network URLs."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import manual_job_links as manual

SUBMITTED = "https://www.capitalonecareers.com/job/-/-/234/104316915040?source=jobad"
SIGNUP = "https://capitalone.eightfold.ai/careers/join?jtn_form_id=Capital_One_Join_Talent_Network_Form"
DETAIL = "https://capitalone.eightfold.ai/careers/job/104316915040?source=jobad"
# Synthetic description with distinct responsibilities and qualifications;
# do not depend on the public posting staying open.
JD = ("Responsibilities: Design and maintain financial data pipelines, support Agile teams, and test software changes. "
      "Qualifications: Experience writing Python and SQL, troubleshooting production workflows and developing ETL systems. "
      "Preferred skills: Cloud platforms, data modeling, and distributed processing. ") * 7


def page(jd=JD):
    job = {"@type": "JobPosting", "title": "Data Engineer 4", "identifier": {"value": "R1006849"},
           "hiringOrganization": {"name": "Capital One"}, "description": jd}
    return '<script type="application/ld+json">' + json.dumps(job) + '</script><a href="' + SIGNUP + '">Join our network</a>'


class ExactJobLinkTests(unittest.TestCase):
    def test_structured_job_remains_on_submitted_employer_page(self):
        with patch.object(manual, "_fetch_public_page", return_value=page()), \
             patch.object(manual, "resolve_original_ats") as resolve, \
             patch.object(manual, "resolve_full_jd") as finalize:
            got = manual.fetch_manual_job(SUBMITTED)
        self.assertEqual(got["url"], SUBMITTED)
        self.assertEqual(got["original_url"], SUBMITTED)
        self.assertEqual(got["requisition_id"], "R1006849")
        self.assertEqual(got["description"], JD.strip())
        self.assertTrue(got["description_complete"])
        self.assertTrue(got["company_verified"])
        resolve.assert_not_called()
        finalize.assert_not_called()

    def test_talent_network_direct_link_is_invalid_without_fetch(self):
        with patch.object(manual, "_fetch_public_page") as fetch:
            got = manual.fetch_manual_job(SIGNUP)
        self.assertTrue(got["invalid_job_link"])
        self.assertFalse(got["description_complete"])
        self.assertFalse(got["description_usable"])
        fetch.assert_not_called()

    def test_incomplete_structured_job_is_not_replaced_by_signup(self):
        short = "Responsibilities: Build data pipelines. Qualifications: SQL experience."
        with patch.object(manual, "_fetch_public_page", return_value=page(short)), \
             patch.object(manual, "resolve_original_ats", side_effect=lambda job: dict(job, original_url=SIGNUP)), \
             patch.object(manual, "resolve_full_jd") as finalize:
            got = manual.fetch_manual_job(SUBMITTED)
        self.assertEqual(got["url"], SUBMITTED)
        self.assertEqual(got["description"], short)
        self.assertFalse(got["description_complete"])
        self.assertEqual(got["requisition_id"], "R1006849")
        finalize.assert_not_called()

    def test_eightfold_job_detail_is_not_a_talent_network(self):
        self.assertFalse(manual._non_posting_url(DETAIL))
        self.assertTrue(manual._non_posting_url(SIGNUP))

    def test_invalid_url_is_held_before_resume_generation(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            with patch.multiple(manual, STATE_DIR=root, MANUAL_DIR=root / "manual_job_links",
                                STATE_FILE=root / "manual_jobs.json", WORK_DIR=root / "work",
                                ARTIFACT_DIR=root / "resumes"), \
                 patch.object(manual, "run_shared_resume_pipeline") as generate:
                job = manual.add_links([SIGNUP])[0]
                got = manual.process_job(job["key"])
                self.assertEqual(got["status"], "INVALID_JOB_LINK")
                self.assertFalse(got["description_complete"])
                generate.assert_not_called()

    def test_legacy_bad_resolution_is_refetched_from_original_source(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            with patch.multiple(manual, STATE_DIR=root, MANUAL_DIR=root / "manual_job_links",
                                STATE_FILE=root / "manual_jobs.json", WORK_DIR=root / "work",
                                ARTIFACT_DIR=root / "resumes"), \
                 patch.object(manual, "_fetch_public_page", return_value=page()) as fetch, \
                 patch.object(manual, "run_shared_resume_pipeline", return_value={
                     "next_action": "HOLD_ATS_REVIEW", "ats_audit": {}
                 }) as generate:
                job = manual.add_links([SUBMITTED])[0]
                state = manual._load_state()
                state["jobs"][job["key"]].update(original_url=SIGNUP, url=SIGNUP,
                    description="Unrelated form", description_complete=True, description_usable=True,
                    status="HOLD_RESUME_ERROR")
                manual._save_state(state)
                manual.process_job(job["key"])
                fetch.assert_called_once_with(SUBMITTED)
                self.assertEqual(generate.call_args.args[0]["url"], SUBMITTED)
                self.assertEqual(generate.call_args.args[0]["description"], JD.strip())


if __name__ == "__main__":
    unittest.main()
