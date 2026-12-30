"""JD-dependent AI depth, independent of profile/client identity."""
import unittest
from copy import deepcopy

from app import resume_ai_policy as policy
from app.master_resume import load_master_resume
from app.profile2_resume import _validate_rewrite


def ai_count(bullets):
    return sum(bool(policy.AI_EXPERIENCE_PATTERN.search(b)) for b in bullets)


def secondary_fixture():
    # Synthetic current retail client with the same kinds of AI responsibilities.
    return {
        "summary":"Senior Data Engineer experienced in SQL, Python and Azure.",
        "skills":{"Programming Languages":["Python","SQL"],"AI/ML Data Engineering":["LangChain","LangGraph","Azure OpenAI"]},
        "experience":[
            {"company":"Recent Retail Client","bullets":[
                "Developed Python and SQL pipelines for retail inventory reporting.",
                "Optimized data workloads, reducing runtime by 30%.",
                "Developed a RAG workflow using Azure OpenAI and LangChain to retrieve relevant pipeline documentation for SQL review and troubleshooting.",
                "Built LangGraph agent workflows combining LLM reasoning, document retrieval, tool calling and human review to assist pipeline failure investigation and data quality analysis.",
            ],"environment":"Python, SQL, Azure OpenAI, LangChain, LangGraph"},
            {"company":"Older Healthcare Client","bullets":["Built SQL pipelines for healthcare reporting."],"environment":"SQL"},
            {"company":"Older Financial Client","bullets":["Developed Python pipelines for financial reporting."],"environment":"Python"},
        ]}
    

class SharedAIPolicyTests(unittest.TestCase):
    def test_primary_regular_jd_one_explicit_ai_jd_two(self):
        row=load_master_resume()["experience"][0]
        regular="Design Python and PySpark ETL pipelines with data quality checks."
        explicit="Build AI and machine learning data pipelines, including anomaly detection, validation and model inputs."
        for jd,count in [(regular,1),(explicit,2)]:
            with self.subTest(jd=jd):
                plan=policy.fidelity_ai_plan(jd,row)
                self.assertEqual(plan["max_ai_bullets"],count)
                bullets=policy.enforce_current_ai_bullets(row["bullets"],row,jd,primary=True)
                self.assertEqual(ai_count(bullets),count)
                self.assertEqual(len(bullets),len(row["bullets"]))
                self.assertEqual(len(set(bullets)),len(bullets))

    def test_secondary_uses_actual_current_client_and_named_ai_tools(self):
        base=secondary_fixture()
        row=base["experience"][0]
        normal="Develop SQL data pipelines and troubleshoot pipeline failures."
        explicit="Build RAG solutions in Azure OpenAI with LangChain and LangGraph for data quality analysis."
        for jd,count in [(normal,1),(explicit,2)]:
            with self.subTest(jd=jd):
                plan=policy.current_role_ai_plan(jd,row)
                self.assertEqual(plan["company"],"Recent Retail Client")
                self.assertEqual(plan["max_ai_bullets"],count)
                bullets=policy.enforce_current_ai_bullets(row["bullets"],row,jd,positioned=True)
                self.assertEqual(ai_count(bullets),count)
                self.assertEqual(len(bullets),len(row["bullets"]))
                self.assertEqual(bullets[1],row["bullets"][1])
                self.assertNotIn("Fidelity"," ".join(bullets))
                self.assertNotIn("trading"," ".join(bullets))
        self.assertIn("LangChain"," ".join(policy.enforce_current_ai_bullets(row["bullets"],row,explicit,positioned=True)))
        self.assertIn("LangGraph"," ".join(policy.enforce_current_ai_bullets(row["bullets"],row,explicit,positioned=True)))

    def test_specific_ai_keyword_can_select_only_relevant_project(self):
        row=secondary_fixture()["experience"][0]
        jd="LangGraph"
        plan=policy.current_role_ai_plan(jd,row)
        self.assertEqual(plan["max_ai_bullets"],1)
        self.assertIn("LangGraph",plan["source_bullet"])
        bullets=policy.enforce_current_ai_bullets(row["bullets"],row,jd,positioned=True)
        self.assertEqual(ai_count(bullets),1)
        self.assertNotIn("LangChain"," ".join(bullets))

    def test_more_than_two_is_not_arbitrarily_capped(self):
        row=secondary_fixture()["experience"][0]
        row["bullets"].append("Implemented MLflow experiment tracking for machine learning pipeline validation and reproducible model evaluation.")
        jd="Generative AI, RAG, LangGraph, MLflow and model evaluation for AI workflows."
        plan=policy.current_role_ai_plan(jd,row)
        self.assertEqual(plan["max_ai_bullets"],3)
        result=policy.enforce_current_ai_bullets(row["bullets"],row,jd,positioned=True)
        self.assertEqual(ai_count(result),3)

    def test_secondary_real_validator_preserves_older_roles_and_metrics(self):
        base=secondary_fixture()
        raw={"summary":base["summary"],"experience":[{"bullets":list(r["bullets"])} for r in base["experience"]]}
        raw["experience"][0]["bullets"][0]="Built Python and SQL pipelines for retail inventory reporting."
        raw["experience"][1]["bullets"][0]="Built SQL pipelines with LangChain for healthcare reporting."
        raw["experience"][2]["bullets"][0]="Developed Python pipelines with LangGraph for financial reporting."
        for jd,count in [("Develop SQL data pipelines.",1),
                         ("Build RAG using Azure OpenAI and LangGraph for pipeline troubleshooting.",2)]:
            with self.subTest(jd=jd):
                accepted=_validate_rewrite(base,deepcopy(raw),description=jd)
                self.assertIsNotNone(accepted)
                _,roles=accepted
                self.assertEqual(ai_count(roles[0]),count)
                self.assertEqual(ai_count(roles[1])+ai_count(roles[2]),0)
                self.assertEqual(roles[0][1],base["experience"][0]["bullets"][1])
                self.assertEqual([len(x) for x in roles],[len(x["bullets"]) for x in base["experience"]])

    def test_no_ai_experience_fabrication_for_another_profile(self):
        row={"company":"New Client","bullets":["Built SQL data pipelines for healthcare claims."]}
        self.assertIsNone(policy.current_role_ai_plan("Build RAG with LangChain",row))
        self.assertEqual(policy.enforce_current_ai_bullets(row["bullets"],row,"Build RAG with LangChain",positioned=True),row["bullets"])


if __name__=="__main__":
    unittest.main()
