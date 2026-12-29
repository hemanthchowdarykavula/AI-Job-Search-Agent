import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app import resume_quality_matrix as m
from app import batch_prepare as batch

JD = ("Required: Python or Scala. Required: Kubernetes administration. "
      "Design and monitor financial transaction pipelines. Preferred: Power BI.")
MATRIX = m.normalize_requirements({"requirements":[
    {"label":"Python or Scala","priority":"required","type":"skill","jd_quote":"Python or Scala","keyword_groups":[["Python","Scala"]]},
    {"label":"Kubernetes administration","priority":"required","type":"experience","jd_quote":"Kubernetes administration","keyword_groups":[["Kubernetes"]]},
    {"label":"Design and monitor financial transaction pipelines","priority":"responsibility","type":"experience","jd_quote":"Design and monitor financial transaction pipelines"},
    {"label":"Power BI","priority":"preferred","type":"skill","jd_quote":"Power BI","keyword_groups":[["Power BI"]]},
]}, JD)
PDF = "Python. Financial transaction pipelines. Power BI."
MASTER = "Python. Designed and monitored financial transaction pipelines. Power BI."
LEGACY={"human_quality_score":100,"section_score":100,"title_alignment":100}

def rating(findings, claims=None, writing=None, omissions=None):
    return {"findings":findings,"unsupported_claims":claims or [],"omitted_requirements":omissions or [],
            "writing_quality": writing or {k:"full" for k in (
                "specific_project_work","domain_coherence","natural_readability","credible_impact")}}

def finding(i, ats, fit, pdf="", master="", employer=""):
    return {"id":f"R{i:02}","ats":ats,"fit":fit,"pdf_quote":pdf,"master_quote":master,"employer":employer}

def findings():
    return [finding(1,"full","full","Python","Python"),
            finding(2,"missing","missing"),
            finding(3,"partial","partial","Financial transaction pipelines","Designed and monitored financial transaction pipelines"),
            finding(4,"full","full","Power BI","Power BI")]

class MatrixTests(unittest.TestCase):
    def grade(self, f, **kwargs):
        return m.grade_matrix(MATRIX,rating(f,**kwargs),PDF,MASTER,
            {"Finance":"Designed and monitored financial transaction pipelines"},
            {"Finance":"Financial transaction pipelines"},LEGACY)

    def test_full_matrix_penalizes_required_missing_but_or_is_one_criterion(self):
        a=self.grade(findings())
        self.assertEqual(a["requirements_evaluated"],4)
        self.assertLess(a["internal_ats_score"],95)
        self.assertLess(a["recruiter_fit_score"],95)
        self.assertIn("Kubernetes administration",a["mandatory_fit_gaps"])
        self.assertEqual(a["requirement_matrix"][0]["ats_match"],"full")

    def test_fake_quote_never_earns_credit(self):
        f=findings()
        f[1]=finding(2,"full","full","Kubernetes","Kubernetes","Finance")
        a=self.grade(f)
        self.assertEqual(a["requirement_matrix"][1]["ats_match"],"missing")
        self.assertEqual(a["requirement_matrix"][1]["evidence_fit"],"missing")

    def test_unrelated_but_real_quotes_cannot_match_named_tool(self):
        f=findings()
        f[1]=finding(2,"full","full","Python","Python","Finance")
        a=self.grade(f)
        self.assertEqual(a["requirement_matrix"][1]["ats_match"],"missing")
        self.assertEqual(a["requirement_matrix"][1]["evidence_fit"],"missing")

    def test_skills_list_cannot_be_full_professional_experience(self):
        f=findings()
        f[2]=finding(3,"full","full","Financial transaction pipelines","Python","Finance")
        a=self.grade(f)
        self.assertEqual(a["requirement_matrix"][2]["evidence_fit"],"partial")

    def test_no_score_when_matrix_unreviewed(self):
        with self.assertRaises(ValueError):self.grade(findings()[:-1])

    def test_reject_unquoted_jd_requirement(self):
        with self.assertRaises(ValueError):
            m.normalize_requirements({"requirements":[{"label":"AWS certification","priority":"required","type":"qualification","jd_quote":"AWS certification"}]},JD)

    def test_matrix_expansion_retains_existing_ids(self):
        extra={"label":"Monitoring","priority":"responsibility","type":"experience","jd_quote":"monitor financial transaction pipelines"}
        expanded=m.expand_matrix(MATRIX,[extra],JD)
        self.assertEqual(expanded[:-1],MATRIX)
        self.assertEqual(expanded[-1]["id"],"R05")

    def test_preferred_only_review_omission_expands_matrix(self):
        expanded=m.expand_matrix(MATRIX[:-1],[MATRIX[-1]],JD)
        self.assertEqual(expanded,MATRIX)

    def test_keyword_only_resume_never_earns_high_fit(self):
        f=findings()
        f[1]=finding(2,"full","full","Python","Python","Finance")
        a=self.grade(f,writing={"specific_project_work":"partial","domain_coherence":"full",
             "natural_readability":"partial","credible_impact":"full"})
        self.assertFalse(a["both_targets_met"])
        self.assertLess(a["recruiter_fit_score"],95)

    def test_unsupported_claim_is_flagged(self):
        a=self.grade(findings(),claims=[{"pdf_quote":"Power BI","reason":"Unsupported advanced project claim"}])
        self.assertTrue(a["unsupported_claims"])
        self.assertFalse(a["both_targets_met"])

    def test_actual_two_page_pdf_independent_contract(self):
        from reportlab.pdfgen import canvas
        from app import llm_resume_writer as writer
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"resume.pdf"
            c=canvas.Canvas(str(path))
            c.drawString(72,720,"Python. Financial transaction pipelines. Power BI.")
            c.drawString(72,700,"Professional Experience, Technical Skills, Professional Summary.")
            c.showPage();c.drawString(72,720,"Education and documented financial data engineering work.");c.save()
            job=SimpleNamespace(title="Data Engineer",description=JD)
            base={"skills":{"Skills":["Python","Power BI"]},"experience":[
                {"company":"Finance","bullets":["Designed and monitored financial transaction pipelines"]}]}
            def fake_call(job, *, profile_contract):
                self.assertEqual(profile_contract["request_kind"],"independent_pdf_evidence_review")
                self.assertIn("Power BI",profile_contract["prompt"]["rendered_pdf_text"])
                self.assertIn("financial transaction pipelines",profile_contract["prompt"]["verified_master_evidence"])
                return profile_contract["validate"](rating(findings()))
            with patch.object(writer,"generate_with_llm",side_effect=fake_call):
                a=m.assess_pdf(job,MATRIX,base,path,{"Finance":["Financial transaction pipelines"]},LEGACY)
            self.assertEqual(a["evaluation_status"],"VERIFIED_PDF_EVIDENCE")
            self.assertLess(a["internal_ats_score"],95)

    def test_invalid_review_repaired_against_identical_document(self):
        from app import llm_resume_writer as writer
        job=SimpleNamespace(title="Engineer",description=JD)
        prompts=[]
        def fake_call(job, *, profile_contract):
            prompt=profile_contract["prompt"]
            prompts.append(prompt)
            result=rating(findings()[:-1] if len(prompts)==1 else findings())
            return profile_contract["validate"](result)
        with patch.object(writer,"generate_with_llm",side_effect=fake_call):
            result=m._review_call(job,"independent_pdf_evidence_review",m.REVIEW_INSTRUCTIONS,
                    {"requirement_matrix":MATRIX,"rendered_pdf_text":PDF},
                    lambda value:m.grade_matrix(MATRIX,value,PDF,MASTER,{}, {},LEGACY))
        self.assertEqual(len(prompts),2)
        self.assertEqual(prompts[0]["rendered_pdf_text"],prompts[1]["rendered_pdf_text"])
        self.assertEqual(prompts[0]["requirement_matrix"],prompts[1]["requirement_matrix"])
        self.assertIn("R04",prompts[1]["validation_feedback"])
        self.assertEqual(result["requirements_evaluated"],4)
        self.assertLess(result["recruiter_fit_score"],95)

    def test_invalid_review_never_bypasses_validation(self):
        from app import llm_resume_writer as writer
        job=SimpleNamespace(title="Engineer",description=JD)
        def invalid(job, *, profile_contract):
            return profile_contract["validate"](rating(findings(),claims=[
                {"pdf_quote":"Not in PDF","reason":"Ungrounded claim"}]))
        with patch.object(writer,"generate_with_llm",side_effect=invalid) as call:
            with self.assertRaisesRegex(ValueError,"Unverifiable unsupported-claim"):
                m._review_call(job,"independent_pdf_evidence_review",m.REVIEW_INSTRUCTIONS,{},
                    lambda value:m.grade_matrix(MATRIX,value,PDF,MASTER,{}, {},LEGACY))
        self.assertEqual(call.call_count,m.MAX_REVIEW_ATTEMPTS)

    def test_valid_full_evidence_can_reach_target(self):
        good_pdf="Python. Administered Kubernetes. Designed and monitored financial transaction pipelines. Power BI."
        f=[finding(1,"full","full","Python","Python"),
           finding(2,"full","full","Administered Kubernetes","Administered Kubernetes","Finance"),
           finding(3,"full","full","Designed and monitored financial transaction pipelines","Designed and monitored financial transaction pipelines","Finance"),
           finding(4,"full","full","Power BI","Power BI")]
        roles={"Finance":"Administered Kubernetes. Designed and monitored financial transaction pipelines"}
        a=m.grade_matrix(MATRIX,rating(f),good_pdf,good_pdf,roles,roles,LEGACY)
        self.assertTrue(a["both_targets_met"])
        self.assertEqual((a["internal_ats_score"],a["recruiter_fit_score"]),(100,100))

class OptimizationTests(unittest.TestCase):
    def test_subtarget_retries_and_selects_best_validated_pdf(self):
        with tempfile.TemporaryDirectory() as root:
            root=Path(root); calls=[]
            job=SimpleNamespace(title="Data Engineer",company="Example",description=JD)
            def render(*args, **kwargs):
                n=len(calls)+1; d=root/f"draft{n}";d.mkdir()
                doc=d/"resume.docx";pdf=d/"resume.pdf"
                doc.write_text("draft");pdf.write_text(f"PDF {n}")
                calls.append(doc)
                return str(doc),str(pdf),{"passed":True,"attempts":1}
            def promote(doc):
                d=root/"final";d.mkdir();target=d/"resume.docx"
                Path(doc).replace(target);return str(target)
            def audit(ats,fit):
                return {"internal_ats_score":ats,"recruiter_fit_score":fit,
                        "unsupported_claims":[],"both_targets_met":ats>=95 and fit>=95}
            with patch.object(m,"extract_matrix",return_value=MATRIX), \
                 patch.object(batch,"generate_with_llm",side_effect=[{"v":1},{"v":2},{"v":3}]) as gen, \
                 patch.object(batch,"_render_draft",side_effect=render), \
                 patch.object(batch,"ats_audit",return_value={"passed":True,"quality_gates":{},"human_quality_score":95}), \
                 patch.object(batch,"Document"),patch.object(batch,"_experience_bullets",return_value={}), \
                 patch.object(m,"assess_pdf",side_effect=[audit(83,84),audit(92,93),audit(97,88)]), \
                 patch.object(batch,"_promote_approved_resume",side_effect=promote), \
                 patch.object(batch,"validate_docx_pdf_parity",return_value={"passed":True}), \
                 patch.object(batch,"DRAFT_RESUME_DIR",str(root/"temporary")):
                path,pdf,a,validation,history=batch._prepare_matrix_resume(job,{}, {})
            self.assertEqual(gen.call_count,3)
            self.assertEqual(a["selected_attempt"],2)
            self.assertEqual(Path(pdf).read_text(),"PDF 2")
            self.assertEqual(a["optimization_result"],"BEST_VERIFIED_RESUME_BELOW_TARGET")
            self.assertTrue(validation["reviewed_pdf"])
            self.assertTrue(gen.call_args.args[2]["matrix_revision"])

    def test_manual_partial_jd_never_calls_writer(self):
        import json
        raw={"external_id":"manual:partial","company":"Example","title":"Engineer",
             "description":"partial excerpt","description_usable":True,"description_complete":False}
        with tempfile.TemporaryDirectory() as folder:
            input_path=Path(folder)/"report.json";out=Path(folder)/"out.json"
            input_path.write_text(json.dumps({"manual_path":True,"results":[
                {"action":"FINAL_JD_VERIFIED","job":raw,"eligibility":{"experience":{},"sponsorship":{}}}]}))
            with patch.object(batch,"load_profile",return_value={}),patch.object(batch,"generate_with_llm") as writer:
                result=batch.prepare(str(input_path),str(out))
            self.assertFalse(writer.called)
            self.assertIsNone(result[0]["pdf_path"])
            self.assertIn("Full JD required",result[0]["ats_audit"]["error"])

    def test_manual_regeneration_uses_a_fresh_writer_cache_key_per_click(self):
        from app import llm_resume_writer as writer
        import os
        job=SimpleNamespace(title="Engineer",company="Example",description="Python")
        with patch.dict(os.environ, {"OPENAI_API_KEY":"test-only"}), \
             patch.object(writer,"build_prompt",return_value={"same":"prompt"}), \
             patch.object(writer,"_read_cache",return_value={"summary":"cached"}) as cache, \
             patch.object(writer,"_normalize_generated_resume",return_value={}):
            for regen_id in ("first-click","second-click","second-click",None):
                plan={"quality_matrix":MATRIX}
                if regen_id:
                    plan["manual_regeneration_id"]=regen_id
                writer.generate_with_llm(job,coverage_plan=plan)
        keys=[call.args[0] for call in cache.call_args_list]
        self.assertNotEqual(keys[0],keys[1])
        self.assertEqual(keys[1],keys[2])
        self.assertNotEqual(keys[1],keys[3])

    def test_manual_writer_keeps_evidence_context_and_fixed_domains(self):
        from app.llm_resume_writer import build_prompt
        job=SimpleNamespace(title="Engineer",company="Example",description="Azure and BigQuery")
        p=build_prompt(job,coverage_plan={"quality_matrix":MATRIX})
        self.assertEqual(p["technical_source_policy"]["fidelity_sources"],["master_resume_baseline"])
        self.assertEqual(p["employer_cloud_credibility_policy"]["selected_cloud_by_employer"]["Fidelity Investments"],"AWS")
        self.assertIn("financial/trading/investment",p["matrix_writer_rules"])

if __name__ == "__main__":
    unittest.main()
