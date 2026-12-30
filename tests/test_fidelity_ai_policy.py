import unittest
from copy import deepcopy
from types import SimpleNamespace

from app.master_resume import load_master_resume
from app import resume_ai_policy as policy
from app import llm_resume_writer as writer
from app.ats_audit import _metric_tokens, _temporal_credibility_violations


class FidelityAIPolicyTests(unittest.TestCase):
    def setUp(self):
        self.master = load_master_resume()
        self.fidelity = next(r for r in self.master["experience"] if r["company"] == "Fidelity Investments")

    def test_jd_specific_themes_and_source_selection(self):
        pipeline = policy.fidelity_ai_plan("Develop Python and PySpark ETL data pipelines.", self.fidelity)
        quality = policy.fidelity_ai_plan("Data quality, validation, reconciliation, testing and troubleshooting.", self.fidelity)
        collab = policy.fidelity_ai_plan("Collaborate with stakeholders and business users on real-time analytics requirements.", self.fidelity)
        ai = policy.fidelity_ai_plan("Generative AI, anomaly detection, and machine learning.", self.fidelity)
        self.assertEqual(pipeline["theme"], "pipeline_development")
        self.assertEqual(quality["theme"], "data_quality")
        self.assertEqual(collab["theme"], "analytics_collaboration")
        self.assertEqual(ai["theme"], "ai_analytics")
        self.assertIn("Python and PySpark", pipeline["source_bullet"])
        self.assertIn("validation workflows", quality["fallback_bullet"])
        self.assertIn("quantitative and analytics teams", collab["fallback_bullet"])
        self.assertNotIn("Generative AI", ai["fallback_bullet"])
        self.assertIn("AI/ML", ai["fallback_bullet"])

    def test_generic_genai_fluency_does_not_override_main_jd_duties(self):
        description = ("Analyze, design, program and modify commercial applications. "
                       "Write Python code and perform testing and debugging. "
                       "All roles require digital fluency including Generative AI tools.")
        plan = policy.fidelity_ai_plan(description,self.fidelity)
        self.assertEqual(plan["theme"],"pipeline_development")
        self.assertIn("Python and PySpark",plan["fallback_bullet"])
        self.assertFalse(policy.acceptable_ai_bullet(
            "Built AI models using governed financial datasets for downstream analytics.",plan,self.fidelity))

    def test_no_blind_insertion_for_unrelated_jd_or_other_employer(self):
        self.assertIsNone(policy.fidelity_ai_plan("Prepare pastries and operate a bakery oven.", self.fidelity))
        for role in self.master["experience"][1:]:
            self.assertIsNone(policy.fidelity_ai_plan("Develop AI solutions with Python.",role))

    def test_multiple_ai_bullets_consolidated_without_losing_count_or_metrics(self):
        original = self.fidelity["bullets"]
        result = writer._enforce_fidelity_ai_bullet(original, self.fidelity, "Design Python PySpark ETL data pipelines.")
        ai_bullets = [b for b in result if policy.AI_EXPERIENCE_PATTERN.search(b)]
        self.assertEqual(len(result),len(original))
        self.assertEqual(len(set(result)),len(original))
        self.assertEqual(len(ai_bullets),1)
        self.assertIn("Python and PySpark",ai_bullets[0])
        for bullet in original:
            if _metric_tokens(bullet): self.assertIn(bullet,result)

    def test_omitted_ai_bullet_recovered_from_relevant_source(self):
        original = self.fidelity["bullets"]
        cleaned = policy.non_ai_source_alternatives(self.fidelity)
        self.assertEqual(len(cleaned), len(original))
        result = writer._enforce_fidelity_ai_bullet(cleaned,self.fidelity,"Data quality and validation testing, governance, reliability.")
        self.assertEqual(len(result),len(original))
        selected = [b for b in result if policy.AI_EXPERIENCE_PATTERN.search(b)]
        self.assertEqual(len(selected),1)
        self.assertIn("validation workflows",selected[0])
        self.assertIn("financial datasets",selected[0])
        for bullet in original:
            if _metric_tokens(bullet): self.assertIn(bullet,result)

    def test_jd_only_genai_technology_not_attributed_to_fidelity(self):
        raw = deepcopy(self.fidelity["bullets"])
        raw[5] = "Built trading data pipelines using LangChain, RAG and ChatGPT for predictive models."
        result = writer._enforce_fidelity_ai_bullet(raw,self.fidelity,"Build generative AI with LangChain and RAG.")
        self.assertEqual(len(result),len(raw))
        self.assertEqual(sum(bool(policy.AI_EXPERIENCE_PATTERN.search(b)) for b in result),1)
        self.assertNotIn("LangChain"," ".join(result))
        self.assertNotIn("ChatGPT"," ".join(result))
        self.assertIn("AI/ML"," ".join(result))

    def test_older_roles_never_receive_ai_tools(self):
        raw = [{"company":r["company"], "bullets":list(r["bullets"])} for r in self.master["experience"]]
        raw[1]["bullets"][1] = "Used AI and ChatGPT to transform claims data."
        raw[2]["bullets"][1] = "Used LangGraph and machine learning to process retail orders."
        result = writer._normalize_experience(raw,self.master["skills"],matrix_mode=True,
                                              description="Build Python data pipelines and AI workloads.")
        self.assertEqual(sum(bool(policy.AI_EXPERIENCE_PATTERN.search(b)) for b in result[0]["bullets"]),1)
        self.assertFalse(any(policy.AI_EXPERIENCE_PATTERN.search(b) for r in result[1:] for b in r["bullets"]))
        self.assertEqual(_temporal_credibility_violations({r["company"]:r["bullets"] for r in result}),[])
        self.assertEqual(len(_temporal_credibility_violations({"Cigna Healthcare":["Used ChatGPT."],
                                                            "Target Corporation":["Built machine learning pipelines."]})),2)

    def test_model_can_keep_natural_jd_aligned_ai_rewrite(self):
        raw = deepcopy(self.fidelity["bullets"])
        rewrite = "Validated governed trading and market datasets for AI/ML workloads, standardizing data quality checks to improve the reliability of inputs for predictive modeling."
        raw[5] = rewrite
        result = writer._enforce_fidelity_ai_bullet(raw,self.fidelity,
                                                      "Build governed datasets, data quality checks and validation.")
        self.assertIn(rewrite,result)
        self.assertEqual(sum(bool(policy.AI_EXPERIENCE_PATTERN.search(b)) for b in result),1)


if __name__ == "__main__":
    unittest.main()
