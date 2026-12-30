"""A candidate's own declared skills must survive a planner false-negative."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from app import resume_quality_matrix as m, llm_resume_writer as writer

JD="Hands-on Git experience. Build production ETL/ELT pipelines. Required: Python or Scala. Advanced Kubernetes administration."
MATRIX=m.normalize_requirements({"requirements":[
    {"label":"Hands-on Git experience","type":"experience","priority":"required","jd_quote":"Hands-on Git experience"},
    {"label":"Production ETL/ELT pipelines","type":"experience","priority":"responsibility","jd_quote":"Build production ETL/ELT pipelines","keyword_groups":[["ETL"],["ELT"]]},
    {"label":"Python or Scala","type":"skill","priority":"required","jd_quote":"Required: Python or Scala","keyword_groups":[["Python"],["Scala"]]},
    {"label":"Kubernetes administration","type":"experience","priority":"required","jd_quote":"Advanced Kubernetes administration","keyword_groups":[["Kubernetes"]]},
]}, JD)
MASTER={"skills":{"DevOps":["Git"],"Data":["ETL"],"Languages":["Python","Scala (Basic)"]},
        "experience":[{"company":"Finance","bullets":["Developed market data ETL pipelines."]}]}
PAYLOAD={"summary":"Data engineer.","skills":{"Languages":["Scala (Basic)"]},
         "experience":[{"company":"Finance","bullets":["Developed market data ETL pipelines."]}]}

class DeclaredSkills(unittest.TestCase):
    def test_false_missing_skill_recovered_without_project_claim(self):
        rows=[{"id":r["id"],"availability":"missing"} for r in MATRIX]
        plan=m.recover_declared_skill_opportunities(MATRIX,rows,MASTER)
        self.assertEqual([r["availability"] for r in plan],["partial","partial","partial","missing"])
        self.assertEqual(plan[0]["source_quote"],"Git")
        self.assertEqual(plan[0]["employer"],"")
        self.assertEqual(plan[0]["recovery_source"],"declared_technical_skills")

    def test_planner_failure_still_recovers_relevant_skills(self):
        plan=m.recover_declared_skill_opportunities(MATRIX,[],MASTER)
        self.assertEqual({r["id"] for r in plan},{"R01","R02","R03"})

    def test_source_quote_error_does_not_discard_other_rows(self):
        rows=[{"id":r["id"],"availability":"full" if r["id"]=="R01" else "missing",
               "source_quote":"Unsupported quotation" if r["id"]=="R01" else "",
               "employer":"Finance","wording_strategy":""} for r in MATRIX]
        with patch.object(writer,"generate_with_llm",side_effect=lambda j,profile_contract:profile_contract["validate"]({"opportunities":rows})):
            plan=m.plan_source_evidence(SimpleNamespace(description=JD,title="Engineer"),MATRIX,MASTER)
        self.assertEqual(plan[0]["source_quote"],"Git")
        self.assertEqual(plan[0]["availability"],"partial")
        self.assertEqual(plan[-1]["availability"],"missing")

    def test_known_skills_restored_even_when_no_keyword_groups(self):
        result=m.restore_verified_skills(PAYLOAD,MATRIX,MASTER)
        self.assertIn("Git",result["skills"]["DevOps"])
        self.assertIn("ETL",result["skills"]["Data"])
        self.assertEqual(result["skills"]["Languages"],["Scala (Basic)"])
        self.assertNotIn("Kubernetes",str(result))
        self.assertEqual(result["experience"],PAYLOAD["experience"])

    def test_actual_alternatives_merged_without_turning_and_into_or(self):
        self.assertEqual(MATRIX[1]["keyword_groups"],[["ETL","ELT"]])
        self.assertEqual(MATRIX[2]["keyword_groups"],[["Python","Scala"]])
        self.assertEqual(m.required_literal_groups({"type":"skill","jd_quote":"Python and Scala","keyword_groups":[["Python"],["Scala"]]}),[["Python"],["Scala"]])

    def test_unmatched_requirements_explicitly_rechecked_on_revision(self):
        audit={"requirement_matrix":[{**r,"ats_match":"missing","evidence_fit":"missing"} for r in MATRIX]}
        feedback=m.revision_feedback(audit,source_plan=m.recover_declared_skill_opportunities(MATRIX,[],MASTER))
        self.assertEqual({r["id"] for r in feedback["actionable_supported_gaps"]},{"R01","R02","R03"})
        self.assertEqual({r["id"] for r in feedback["recheck_previously_unmatched_gaps"]},{"R04"})
