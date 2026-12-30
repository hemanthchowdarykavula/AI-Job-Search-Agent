import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import HTTPException
from app import declared_skills as registry, manual_job_links as manual
from app import resume_quality_matrix as matrix

BASE={"skills":{"Programming":["Python"]},"experience":[{"company":"Finance","bullets":["Developed trading data pipelines."]}]}

class DeclaredSkillInventoryTests(unittest.TestCase):
    def test_no_automatic_declaration_from_job_description(self):
        with tempfile.TemporaryDirectory() as path:
            rows=registry.suggestions([{"company":"Example","description_complete":True,
                 "description":"Required: Apache Flink and Kubernetes"}],BASE,[],lambda term,text:matrix.group_match([term],text))
            self.assertTrue(any(x["value"]=="Kubernetes" for x in rows))
            self.assertEqual(registry.read("primary",path),[])
            self.assertEqual(registry.overlay(BASE,"Kubernetes", "primary",lambda term,text:matrix.group_match([term],text),state_dir=path),BASE)

    def test_candidate_declares_skills_without_employer_evidence(self):
        with tempfile.TemporaryDirectory() as path,patch.dict(os.environ,{"JOB_AGENT_STATE_DIR":path}):
            registry.save("primary","Big Data & Data Processing",["Apache Flink","Apache Iceberg"],attested=True)
            out=matrix.master_for_job(SimpleNamespace(description="Build Apache Flink pipelines"),BASE)
            self.assertIn("Apache Flink",out["skills"]["Big Data & Data Processing"])
            self.assertNotIn("Apache Iceberg",str(out))
            self.assertEqual(out["experience"],BASE["experience"])
            self.assertEqual(registry.read("profile2"),[])
            self.assertIn("Candidate-declared",out["supplemental_general_skills"][0]["provenance"])

    def test_attestation_required_and_removal_persistent(self):
        with tempfile.TemporaryDirectory() as path:
            with self.assertRaises(ValueError):
                registry.save("primary","Cloud",["Kubernetes"],attested=False,state_dir=path)
            self.assertEqual(registry.read("primary",path),[])
            registry.save("primary","Cloud",["Kubernetes","kubernetes"],attested=True,state_dir=path)
            self.assertEqual(len(registry.read("primary",path)),1)
            registry.remove("primary","Kubernetes",state_dir=path)
            self.assertEqual(registry.read("primary",path),[])

    def test_profile_specific_api_and_invalid_attestation(self):
        with tempfile.TemporaryDirectory() as path,patch.object(manual,"STATE_DIR",Path(path)), \
             patch.object(manual,"api_declared_skills",return_value={"ok":True}):
            with self.assertRaises(HTTPException) as error:
                manual.api_save_declared_skills(manual.DeclaredSkillInput(category="Cloud",skills=["AWS Lambda"]))
            self.assertEqual(error.exception.status_code,400)
            manual.as_profile2(manual.api_save_declared_skills,
                manual.DeclaredSkillInput(category="Cloud",skills=["AWS Lambda"],attested=True))
            self.assertEqual(registry.read("primary",path),[])
            self.assertEqual(registry.read("profile2",path)[0]["value"],"AWS Lambda")

    def test_declared_skill_keeps_proficiency(self):
        with tempfile.TemporaryDirectory() as path:
            registry.save("primary","Languages",["Scala (Basic)"],attested=True,state_dir=path)
            out=registry.overlay(BASE,"Scala experience","primary",lambda t,x:matrix.group_match([t],x),state_dir=path)
            self.assertEqual(out["skills"]["Programming Languages"],["Scala (Basic)"])
            self.assertEqual(BASE["skills"],{"Programming":["Python"]})
