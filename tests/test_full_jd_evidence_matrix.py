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

    def test_each_revision_gets_all_match_states_and_actions(self):
        first=self.grade(findings())
        latest=self.grade([*findings()[:2],finding(3,"missing","missing"),findings()[3]])
        plan=[{"id":"R02","availability":"missing"},{"id":"R03","availability":"partial"}]
        result=m.revision_feedback(first,source_plan=plan,last_audit=latest)
        before=result["best_draft_requirement_review"]
        after=result["most_recent_draft_requirement_review"]
        self.assertEqual(len(before["requirements"]),len(MATRIX))
        self.assertEqual(before["counts"]["ats"],{"full":2,"partial":1,"missing":1})
        self.assertEqual(after["counts"]["ats"],{"full":2,"partial":0,"missing":2})
        actions={r["id"]:r["action"] for r in before["requirements"]}
        self.assertEqual(actions["R01"],"preserve")
        self.assertEqual(actions["R02"],"no_documented_match")
        self.assertEqual(actions["R03"],"rewrite_supported_gap")
        self.assertIn("excluded",before["not_applicable_to_resume_score"])

    def test_strong_dimensions_are_independently_protected(self):
        initial=self.grade([finding(1,"full","partial","Python","Python"),*findings()[1:]])
        feedback=m.revision_feedback(initial, {"summary":"Python experience",
            "skills":{"Languages":["Python"],"BI":["Power BI"]},"experience":[]})
        self.assertIn("R01",feedback["preserve_strong_ats"])
        self.assertNotIn("R01",feedback["preserve_strong_fit"])
        self.assertTrue(any(x["quote"]=="Python" for x in feedback["protected_match_anchors"]))
        row=next(x for x in feedback["best_draft_requirement_review"]["requirements"] if x["id"]=="R01")
        self.assertTrue(row["preserve_ats"])
        self.assertFalse(row["preserve_fit"])

    def test_anchor_repair_preserves_original_role_and_skills(self):
        prior={"summary":"Built data solutions.","skills":{"Languages":["Python"],"BI":["Power BI"]},
               "experience":[{"company":"Finance","bullets":["Designed financial transaction pipelines","Other work"]},
                             {"company":"Healthcare","bullets":["Healthcare claims work"]}]}
        review={"requirement_matrix":[
            {"id":"R01","label":"Python","ats_match":"full","evidence_fit":"partial",
             "pdf_evidence":"Python","searchable_terms":["Python"]},
            {"id":"R03","label":"Financial pipelines","type":"experience","ats_match":"partial",
             "evidence_fit":"full","pdf_evidence":"financial transaction pipelines","employer":"Finance"}]}
        updated={"summary":"Improved summary.","skills":{"BI":["Power BI"]},
                 "experience":[{"company":"Finance","bullets":["Unrelated replacement","Improved other work"]},
                               {"company":"Healthcare","bullets":["Improved claims work"]}]}
        repaired=m.preserve_strong_payload(updated,m.strong_match_anchors(review,prior))
        self.assertEqual(repaired["skills"]["Languages"],["Python"])
        self.assertEqual(repaired["experience"][0]["bullets"],["Designed financial transaction pipelines","Improved other work"])
        self.assertEqual(repaired["experience"][1]["bullets"],["Improved claims work"])

    def test_best_draft_never_promotes_lost_strong_match(self):
        def audit(score, grades):
            return {"passed":True,"internal_ats_score":score,"recruiter_fit_score":score,
                    "requirement_matrix":[{"id":rid,"label":rid,"ats_match":ats,"evidence_fit":fit}
                                          for rid,ats,fit in grades]}
        first={"attempt":1,"audit":audit(80,[("R01","full","partial"),("R02","missing","missing")])}
        regressed={"attempt":2,"audit":audit(90,[("R01","partial","full"),("R02","full","full")])}
        improved={"attempt":3,"audit":audit(92,[("R01","full","partial"),("R02","full","full")])}
        best,losses=m.select_best_preserving_matches([first,regressed,improved])
        self.assertEqual(best["attempt"],3)
        self.assertEqual(losses[2],[{"id":"R01","requirement":"R01","dimension":"ats","previous":"full","current":"partial"}])
        self.assertEqual(losses[3],[])
        only_best,_=m.select_best_preserving_matches([first,regressed])
        self.assertEqual(only_best["attempt"],1)

    def test_skill_groups_are_repaired_without_adding_new_skills(self):
        from app.llm_resume_writer import _regroup_matrix_skills
        source={"Languages":["Python","SQL"],"Visualization":["Power BI"],"Platforms":["Snowflake"]}
        generated={"Cloud":["Python","Snowflake"],"Other":["Power BI","Python"]}
        self.assertEqual(_regroup_matrix_skills(generated,source),{
            "Programming Languages":["Python"],"Data Warehousing & Lakehouse":["Snowflake"],"Data Visualization & BI":["Power BI"]})

    def test_fragmented_capital_one_style_groups_are_consolidated(self):
        from app.llm_resume_writer import _regroup_matrix_skills, _compact_matrix_skills
        from app.master_resume import load_master_resume
        generated = {
            "Distributed Processing & Streaming": ["Spark Structured Streaming"],
            "Big Data & Data Processing": ["Apache Spark", "PySpark"],
            "Microsoft Azure": ["Microsoft Azure"],
            "Cloud Platforms (Azure)": ["Azure Data Factory", "ADLS Gen2"],
            "AWS": ["Glue Data Catalog"],
            "Cloud Platforms (AWS)": ["AWS Glue", "AWS Glue Data Catalog"],
            "Data Transformation, Orchestration & Testing": ["ETL Pipeline Design", "Data Validation"],
            "Data Integration & Orchestration": ["dbt", "Apache Airflow"],
            "Data Quality & Governance": ["Great Expectations"],
            "Data Warehousing & Lakehouse": ["Medallion Architecture", "Slowly Changing Dimensions (SCD Type 2)"],
            "Data Modeling": ["Dimensional Modeling"],
            "Data Warehousing": ["Snowflake"],
        }
        grouped = _compact_matrix_skills(_regroup_matrix_skills(generated,load_master_resume()["skills"]))
        self.assertEqual(len(grouped),7)
        self.assertEqual(grouped["Big Data & Data Processing"],["Spark Structured Streaming","Apache Spark","PySpark"])
        self.assertEqual(grouped["Cloud Platforms (Microsoft Azure)"],["Azure Data Factory","ADLS Gen2"])
        self.assertEqual(grouped["Cloud Platforms (Amazon Web Services / AWS)"],["AWS Glue Data Catalog","AWS Glue"])
        self.assertIn("ETL Pipeline Design",grouped["Data Integration & Orchestration"])
        self.assertIn("Data Validation",grouped["Data Quality & Governance"])
        self.assertIn("Slowly Changing Dimensions (SCD Type 2)",grouped["Data Modeling"])

    def test_full_fit_protects_entire_project_context_not_just_keyword(self):
        source = "Validated financial transaction pipelines against reconciliation rules."
        prior = {"skills":{},"summary":"","experience":[{"company":"Finance","bullets":[source,"Other work"]}]}
        review = {"requirement_matrix":[{"id":"R01","type":"experience","label":"Reconciliation",
            "ats_match":"full","evidence_fit":"full","pdf_evidence":"financial transaction pipelines","employer":"Finance"}]}
        changed = {"skills":{},"summary":"","experience":[{"company":"Finance","bullets":[
            "Created financial transaction pipelines.","Improved other work"]}]}
        repaired=m.preserve_strong_payload(changed,m.strong_match_anchors(review,prior))
        self.assertEqual(repaired["experience"][0]["bullets"],[source,"Improved other work"])

    def test_generated_docx_has_no_footers_and_preserves_all_employer_bullets(self):
        from app import reference_resume_formatter as formatter
        from app.master_resume import master_resume_payload, load_master_resume
        from app.ats_audit import _experience_bullets
        from docx import Document
        master=load_master_resume()
        with tempfile.TemporaryDirectory() as folder, patch.object(formatter,"ROOT",Path(folder)):
            for master_mode in (True, False):
                payload=master_resume_payload()
                payload["_master_mode"]=master_mode
                if not master_mode:
                    payload["summary"]="Experienced data engineer building reliable data systems."
                path=formatter.render_llm_resume(SimpleNamespace(company="Example",title="Data Engineer",matrix_source_only=True),{},payload,output_dir="resumes")
                doc=Document(path)
                self.assertTrue(formatter.validate_master_format_contract(path)["passed"])
                self.assertFalse(any(p.text.startswith(("Environment:","Skills:")) for p in doc.paragraphs))
                actual=_experience_bullets(doc.paragraphs)
                self.assertEqual({k:len(v) for k,v in actual.items()},
                    {r["company"]:len(r["bullets"]) for r in master["experience"]})

    def test_pdf_validator_rejects_environment_footer(self):
        from app import pdf_export
        pages=["Professional Summary Technical Skills Professional Experience Fidelity Investments",
               "Cigna Healthcare Target Corporation Education"]
        sections=["PROFESSIONAL SUMMARY","TECHNICAL SKILLS","PROFESSIONAL EXPERIENCE","EDUCATION"]
        with tempfile.TemporaryDirectory() as folder:
            pdf=Path(folder)/"resume.pdf";pdf.write_bytes(b"test")
            with patch.object(pdf_export,"validate_experience_start_rule",return_value={"passed":True}), \
                 patch.object(pdf_export,"_docx_signature",return_value={"paragraphs":sections,"sections":sections}), \
                 patch.object(pdf_export,"_pdf_pages_text",return_value=pages), \
                 patch.object(pdf_export,"_pdf_font_contract",return_value=(True,["Calibri"],[],False)):
                clean=pdf_export.validate_docx_pdf_parity("test.docx",str(pdf))
                self.assertTrue(clean["passed"],clean["reason"])
                self.assertTrue(clean["environment_footers_removed"])
                pages[1]+=" Environment: AWS"
                invalid=pdf_export.validate_docx_pdf_parity("test.docx",str(pdf))
                self.assertFalse(invalid["passed"])
                self.assertIn("unexpected Environment footer",invalid["reason"])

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

    def test_screening_is_not_resume_score_and_conditional_planning_is_preferred(self):
        jd=JD+" Must travel 10%. Visa requires 3 days in office. Develop cost estimates as needed. Design travel data pipelines."
        raw=[dict(r) for r in MATRIX]+[
            {"label":"Travel availability","priority":"required","type":"qualification","jd_quote":"Must travel 10%"},
            {"label":"Required in-office attendance","priority":"required","type":"qualification","jd_quote":"Visa requires 3 days in office"},
            {"label":"Software project cost estimation","priority":"responsibility","type":"experience","jd_quote":"Develop cost estimates as needed"},
            {"label":"Design travel data pipelines","priority":"responsibility","type":"experience","jd_quote":"Design travel data pipelines"}]
        matrix=m.normalize_requirements({"requirements":raw},jd)
        self.assertEqual([r["label"] for r in matrix], [r["label"] for r in MATRIX]+["Software project cost estimation","Design travel data pipelines"])
        self.assertEqual(matrix[-2]["priority"],"preferred")
        self.assertEqual(m.expand_matrix(matrix,raw[4:6],jd),matrix)

    def test_higher_experience_satisfies_degree_or_years_without_exact_keyword(self):
        jd="Bachelor's degree, OR 3+ years of relevant work experience."
        matrix=m.normalize_requirements({"requirements":[{
            "label":"Degree or three years","priority":"required","type":"qualification",
            "jd_quote":jd,"keyword_groups":[["Bachelor's degree","3+ years of relevant work experience"]]}]},jd)
        self.assertEqual(matrix[0]["keyword_groups"],[])
        # Also handle older matrices defensively, independent of fresh extraction.
        matrix[0]["keyword_groups"]=[["Bachelor's degree","3+ years of relevant work experience"]]
        pdf="Senior Data Engineer with more than five years of relevant work experience"
        master="Senior Data Engineer with 5+ years of experience"
        review=rating([finding(1,"full","full",pdf,master)])
        audit=m.grade_matrix(matrix,review,pdf,master,{}, {},LEGACY)
        self.assertEqual(audit["internal_ats_score"],100)
        self.assertEqual(audit["recruiter_fit_score"],100)
        self.assertFalse(audit["mandatory_fit_gaps"])
        from app import llm_resume_writer as writer
        job=SimpleNamespace(title="Engineer",description=jd)
        base={"summary":[master],"experience":[]}
        row={"id":"R01","availability":"full","source_quote":master,"employer":"","wording_strategy":"State verified years"}
        with patch.object(writer,"generate_with_llm",side_effect=lambda j,profile_contract:profile_contract["validate"]({"opportunities":[row]})):
            plan=m.plan_source_evidence(job,matrix,base)
        self.assertEqual(plan[0]["availability"],"full")
        self.assertFalse(m.semantic_qualification_group("qualification",["Certified Scrum Master"]))
        # Literal checks still protect explicitly named certifications.
        self.assertFalse(m.semantic_qualification_group("qualification",["AWS Certified Solutions Architect"]))

    def test_example_fragment_does_not_double_count_parent_competency(self):
        jd="Digital fluency with emerging technologies such as Generative AI tools (e.g. ChatGPT)."
        parent={"label":"Digital fluency","priority":"required","type":"skill","jd_quote":"Digital fluency with emerging technologies","keyword_groups":[]}
        example={"label":"Generative AI example","priority":"preferred","type":"skill","jd_quote":"such as Generative AI tools (e.g. ChatGPT)","keyword_groups":[["ChatGPT"]]}
        matrix=m.normalize_requirements({"requirements":[parent,example]},jd)
        self.assertEqual(len(matrix),1)
        self.assertEqual(m.expand_matrix(matrix,[example],jd),matrix)

    def test_illustrative_tools_are_not_mandatory_but_named_requirements_remain(self):
        jd="Digital fluency and emerging technologies such as Generative AI tools (e.g. ChatGPT). Required: Python."
        matrix=m.normalize_requirements({"requirements":[
            {"label":"Digital fluency","priority":"required","type":"skill","jd_quote":"Digital fluency and emerging technologies such as Generative AI tools (e.g. ChatGPT)","keyword_groups":[["Generative AI tools","ChatGPT"]]},
            {"label":"Python","priority":"required","type":"skill","jd_quote":"Required: Python","keyword_groups":[["Python"]]}]},jd)
        self.assertEqual(matrix[0]["keyword_groups"],[])
        self.assertEqual(matrix[1]["keyword_groups"],[["Python"]])

    def test_same_or_choice_must_appear_in_source_and_pdf(self):
        self.assertIsNone(m.searchable_group_evidence(["Python","Scala"],"Python","Scala"))
        self.assertEqual(m.searchable_group_evidence(["Python","Scala"],"Python","Python and Scala"),"Python")
        self.assertEqual(m.searchable_group_evidence(["Kubernetes"],"K8s","Kubernetes"),"Kubernetes")

    def test_ats_retrieval_and_professional_depth_are_independent(self):
        pdf="Python. Technical Skills: Kubernetes. Financial transaction pipelines. Power BI."
        source="Python. Technical Skills: Kubernetes. Designed and monitored financial transaction pipelines. Power BI."
        f=findings()
        f[1]=finding(2,"partial","partial","Kubernetes","Kubernetes")
        a=m.grade_matrix(MATRIX,rating(f),pdf,source,{}, {},LEGACY)
        self.assertEqual(a["requirement_matrix"][1]["ats_match"],"full")
        self.assertEqual(a["requirement_matrix"][1]["evidence_fit"],"partial")
        self.assertEqual(a["requirement_matrix"][1]["searchable_terms"],["Kubernetes"])
        self.assertGreater(a["internal_ats_score"],a["recruiter_fit_score"])

    def test_actionable_pdf_writing_issue_reaches_revision_prompt(self):
        r=rating(findings());r["writing_quality"]["natural_readability"]="partial"
        r["writing_issues"]=[
            {"dimension":"natural_readability","pdf_quote":"Financial transaction pipelines","problem":"Generic fragment","rewrite_instruction":"Use concrete documented design action"},
            {"dimension":"natural_readability","pdf_quote":"Not in document","problem":"unfounded","rewrite_instruction":"Ignore"}]
        a=m.grade_matrix(MATRIX,r,PDF,MASTER,{}, {},LEGACY)
        self.assertEqual(len(a["writing_issues"]),1)
        self.assertEqual(m.revision_feedback(a)["actionable_writing_issues"],a["writing_issues"])

    def test_general_supplemental_skill_is_relevant_only_and_not_work_history(self):
        base={"skills":{"Languages":["Python"]},"experience":[{"company":"Finance","bullets":["Designed transaction pipelines"]}]}
        relevant=m.master_for_job(SimpleNamespace(description="Digital fluency with ChatGPT"),base)
        unrelated=m.master_for_job(SimpleNamespace(description="Python database engineer"),base)
        self.assertEqual(unrelated,base)
        self.assertEqual(relevant["experience"],base["experience"])
        self.assertIn("ChatGPT",str(relevant["skills"]))
        self.assertNotIn("ChatGPT",str(base))
        result=m.restore_verified_skills({"summary":"Engineer","skills":{"Languages":["Python"]},"experience":base["experience"]},[],relevant)
        self.assertIn("ChatGPT",str(result["skills"]))
        self.assertEqual(result["experience"],base["experience"])

    def test_prewrite_opportunity_downgrades_misattributed_evidence(self):
        from app import llm_resume_writer as writer
        job=SimpleNamespace(title="Engineer",description=JD)
        base={"skills":{"Skills":["Python","Power BI"]},"experience":[{
             "company":"Finance","bullets":["Designed and monitored financial transaction pipelines"]}]}
        rows=[
            {"id":"R01","availability":"full","source_quote":"Python","employer":"","wording_strategy":"List Python"},
            {"id":"R02","availability":"missing","source_quote":"","employer":"","wording_strategy":"No evidence"},
            {"id":"R03","availability":"full","source_quote":"Designed and monitored financial transaction pipelines","employer":"Finance","wording_strategy":"Retain work"},
            {"id":"R04","availability":"full","source_quote":"Power BI","employer":"","wording_strategy":"List Power BI"}]
        with patch.object(writer,"generate_with_llm",side_effect=lambda j,profile_contract:profile_contract["validate"]({"opportunities":rows})):
            plan=m.plan_source_evidence(job,MATRIX,base)
        self.assertEqual([r["availability"] for r in plan],["full","missing","full","full"])
        rows[2]["employer"]="Not Finance"
        with patch.object(writer,"generate_with_llm",side_effect=lambda j,profile_contract:profile_contract["validate"]({"opportunities":rows})):
            repaired=m.plan_source_evidence(job,MATRIX,base)
        self.assertEqual(repaired[2]["availability"],"partial")
        self.assertEqual(repaired[2]["employer"],"")
        self.assertEqual(repaired[0]["availability"],"full")

    def test_feedback_includes_both_draft_gaps_and_source_opportunity(self):
        a=self.grade(findings())
        plan=[{"id":"R03","availability":"full","source_quote":"Designed and monitored financial transaction pipelines"}]
        f=m.revision_feedback(a,{"best":1},source_plan=plan,last_audit=a,last_payload={"latest":2},history=[{"attempt":1}])
        self.assertEqual(f["target_ats"],95)
        self.assertEqual(f["most_recent_draft"],{"latest":2})
        self.assertEqual(next(r for r in f["best_draft_gaps_ranked"] if r["id"]=="R03")["source_opportunity"],plan[0])
        self.assertIn("R01",f["preserve_full_evidence"])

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
                 patch.object(m,"plan_source_evidence",return_value=[]), \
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
            self.assertEqual([c.kwargs["coverage_plan"]["matrix_draft_attempt"] for c in gen.call_args_list],[1,2,3])
            self.assertEqual(gen.call_args_list[0].kwargs["coverage_plan"]["target_ats"],95)
            self.assertIn("prewrite_source_opportunities",gen.call_args_list[0].kwargs["coverage_plan"])
            self.assertEqual(gen.call_args_list[2].args[2]["previous_ats_score"],92)
            self.assertEqual(a["selected_attempt"],2)
            self.assertEqual(Path(pdf).read_text(),"PDF 2")
            self.assertEqual(a["optimization_result"],"BEST_VERIFIED_RESUME_BELOW_TARGET")
            self.assertTrue(validation["reviewed_pdf"])
            self.assertTrue(gen.call_args.args[2]["matrix_revision"])

    def test_successful_first_draft_stops_and_duplicates_never_re_score(self):
        for payloads, scores, expected_attempts, expected_reviews in (
            ([{"v":1}],[(96,96)],1,1),
            ([{"v":1},{"v":1},{"v":3}],[(80,81),(96,96)],3,2),
            ([{"v":1},{"v":2}],[(90,91),(96,97)],2,2),
        ):
            with self.subTest(payloads=payloads),tempfile.TemporaryDirectory() as folder:
                root=Path(folder); count=[]
                def render(*args,**kwargs):
                    count.append(1);d=root/f"draft{len(count)}";d.mkdir()
                    doc=d/"resume.docx";pdf=d/"resume.pdf";doc.write_text("doc");pdf.write_text("PDF")
                    return str(doc),str(pdf),{"passed":True}
                def promote(doc):
                    d=root/"final";d.mkdir();p=d/"resume.docx";Path(doc).replace(p);return str(p)
                audits=[{"internal_ats_score":a,"recruiter_fit_score":b,"unsupported_claims":[],
                         "both_targets_met":a>=95 and b>=95} for a,b in scores]
                job=SimpleNamespace(title="Engineer",company="Example",description=JD)
                with patch.object(m,"extract_matrix",return_value=MATRIX), \
                     patch.object(m,"plan_source_evidence",return_value=[]), \
                     patch.object(batch,"generate_with_llm",side_effect=payloads) as gen, \
                     patch.object(batch,"_render_draft",side_effect=render), \
                     patch.object(batch,"ats_audit",return_value={"passed":True,"quality_gates":{},"human_quality_score":95}), \
                     patch.object(batch,"Document"),patch.object(batch,"_experience_bullets",return_value={}), \
                     patch.object(m,"assess_pdf",side_effect=audits) as review, \
                     patch.object(batch,"_promote_approved_resume",side_effect=promote), \
                     patch.object(batch,"validate_docx_pdf_parity",return_value={"passed":True}), \
                     patch.object(batch,"DRAFT_RESUME_DIR",str(root/"temporary")):
                    path,pdf,a,validation,history=batch._prepare_matrix_resume(job,{}, {})
                self.assertEqual(gen.call_count,expected_attempts)
                self.assertEqual(review.call_count,expected_reviews)
                self.assertTrue(a["both_targets_met"])
                if expected_attempts==3:
                    self.assertEqual(history[1]["status"],"DUPLICATE_DRAFT")

    def test_jd_first_writer_runs_even_if_prewrite_planner_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            d=Path(folder)
            events=[]
            def generate(*args,**kwargs):
                events.append("writer")
                opportunities=kwargs["coverage_plan"]["prewrite_source_opportunities"]
                self.assertIn("R01",{row["id"] for row in opportunities})
                self.assertNotIn("R02",{row["id"] for row in opportunities})
                return {"v":len(events)}
            def plan(*args):
                events.append("planner")
                raise RuntimeError("planner unavailable")
            def render(*args,**kwargs):
                n=events.count("writer");p=d/f"attempt{n}";p.mkdir()
                doc=p/"resume.docx";pdf=p/"resume.pdf";doc.write_text("doc");pdf.write_text("pdf")
                return str(doc),str(pdf),{"passed":True}
            def promote(doc):
                p=d/"final";p.mkdir();target=p/"resume.docx";Path(doc).replace(target);return str(target)
            def audit(a,f):
                return {"internal_ats_score":a,"recruiter_fit_score":f,"unsupported_claims":[],"both_targets_met":a>=95 and f>=95}
            job=SimpleNamespace(title="Engineer",company="Example",description=JD)
            with patch.object(m,"extract_matrix",return_value=MATRIX), \
                 patch.object(m,"plan_source_evidence",side_effect=plan), \
                 patch.object(batch,"generate_with_llm",side_effect=generate), \
                 patch.object(batch,"_render_draft",side_effect=render), \
                 patch.object(batch,"ats_audit",return_value={"passed":True,"quality_gates":{}}), \
                 patch.object(batch,"Document"),patch.object(batch,"_experience_bullets",return_value={}), \
                 patch.object(m,"assess_pdf",side_effect=[audit(90,91),audit(96,96)]), \
                 patch.object(batch,"_promote_approved_resume",side_effect=promote), \
                 patch.object(batch,"validate_docx_pdf_parity",return_value={"passed":True}), \
                 patch.object(batch,"DRAFT_RESUME_DIR",str(d/"temporary")):
                path,pdf,a,_,_=batch._prepare_matrix_resume(job,{}, {})
            self.assertEqual(events,["planner","writer","writer"])
            self.assertTrue(a["both_targets_met"])
            self.assertTrue(Path(pdf).is_file())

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

    def test_revision_always_calls_model_instead_of_cache(self):
        from app import llm_resume_writer as writer
        import os
        job=SimpleNamespace(title="Engineer",company="Example",description="Python")
        with patch.dict(os.environ,{"OPENAI_API_KEY":"test-only"}), \
             patch.object(writer,"build_prompt",return_value={"same":"prompt"}), \
             patch.object(writer,"_read_cache",return_value={"summary":"cached"}) as cache, \
             patch.object(writer,"_call_responses_api",return_value={"output_text":'{"summary":"fresh"}'}) as api, \
             patch.object(writer,"_summary_contract_violations",return_value=[]), \
             patch.object(writer,"_write_cache"), \
             patch.object(writer,"_normalize_generated_resume",side_effect=lambda x,*a,**k:x):
            for attempt in (1,2,3):
                result=writer.generate_with_llm(job,coverage_plan={"quality_matrix":MATRIX,
                           "matrix_generation_id":"single-run","matrix_draft_attempt":attempt})
                self.assertEqual(result["summary"],"cached" if attempt==1 else "fresh")
        self.assertEqual(cache.call_count,1)
        self.assertEqual(api.call_count,2)
        self.assertNotEqual(api.call_args_list[0].kwargs["cache_key"],api.call_args_list[1].kwargs["cache_key"])

    def test_scan_order_preserves_every_existing_bullet_and_skill(self):
        payload={"summary":"Unchanged","skills":{"BI":["Tableau","Power BI"],"Languages":["SQL","Python"]},
                 "experience":[{"company":"Finance","bullets":["Built operational dashboards",
                    "Designed Python financial transaction pipelines","Maintained data stores"]}]}
        ranked=m.prioritize_payload(payload,MATRIX)
        self.assertEqual(list(ranked["skills"])[0],"Languages")
        self.assertEqual(ranked["skills"]["Languages"][0],"Python")
        self.assertEqual(ranked["experience"][0]["bullets"][0],"Designed Python financial transaction pipelines")
        self.assertCountEqual(ranked["experience"][0]["bullets"],payload["experience"][0]["bullets"])
        self.assertEqual(payload["skills"]["Languages"][0],"SQL")

    def test_restore_only_verified_skill_never_invents_experience(self):
        original={"summary":"Data engineer","skills":{"BI":["Power BI"]},"experience":[{"company":"Finance","bullets":["Pipelines"]}]}
        restored=m.restore_verified_skills(original,MATRIX,{"skills":{"Languages":["Python"]}})
        self.assertIn("Python",restored["skills"]["Languages"])
        self.assertNotIn("Kubernetes",str(restored))
        self.assertEqual(restored["experience"],original["experience"])

    def test_surgical_edit_preserves_untouched_bullets_and_history(self):
        base={"summary":"Old","skills":{"Languages":["Python"]},"experience":[
            {"company":"Finance","bullets":["Strong evidence","Weak bullet"]},
            {"company":"Health","bullets":["Healthcare work"]}]}
        edited=m.apply_targeted_revision(base,{"bullet_replacements":[{"company":"Finance","index":1,"text":"Verified improved bullet"}]})
        self.assertEqual(edited["experience"][0]["bullets"],["Strong evidence","Verified improved bullet"])
        self.assertEqual(edited["experience"][1],base["experience"][1])
        self.assertEqual(edited["skills"],base["skills"])
        self.assertEqual(base["experience"][0]["bullets"][1],"Weak bullet")
        for invalid in ({"experience":[]},{"bullet_replacements":[{"company":"Other","index":0,"text":"Fake"}]},
                       {"bullet_replacements":[{"company":"Finance","index":-1,"text":"Fake"}]}):
            with self.assertRaises(ValueError):m.apply_targeted_revision(base,invalid)

    def test_resume_parse_requires_real_contact_history_and_order(self):
        master={"identity":{"name":"Example Person","contact":{"email":"test@example.com","phone":"(123) 555-0123"}},
                "experience":[{"company":"Finance","title":"Engineer","dates":"Jan 2020 – Present"}],
                "education":[{"school":"University","degree":"Bachelor of Science"}]}
        pdf="Example Person test@example.com (123) 555-0123 Professional Summary Technical Skills Professional Experience Finance Jan 2020 - Present Engineer Education University Bachelor of Science"
        self.assertTrue(m.parse_diagnostics(pdf,master)["passed"])
        bad=m.parse_diagnostics(pdf.replace("test@example.com","").replace("Jan 2020 - Present",""),master)
        self.assertFalse(bad["passed"])
        self.assertIn("email",bad["failed"])
        self.assertIn("dates:Finance",bad["failed"])

    def test_source_utilization_is_not_whole_jd_fit(self):
        a=m.grade_matrix(MATRIX,rating(findings()),PDF,MASTER,{}, {},LEGACY)
        plan=[{"id":"R01","availability":"full"},{"id":"R02","availability":"missing"},
              {"id":"R03","availability":"partial"},{"id":"R04","availability":"full"}]
        self.assertEqual(m.source_utilization(a,plan)["source_utilization_score"],100)
        self.assertLess(a["recruiter_fit_score"],95)

    def test_normalization_replaces_duplicate_bullet_with_distinct_original_work(self):
        from app.llm_resume_writer import _repair_role_bullets
        source=["Designed pipelines for claims data.","Developed healthcare streaming pipelines with Event Hub.",
                "Optimized Spark workloads and cluster configurations, reducing processing time."]
        generated=[source[0],source[2].replace(","," ,"),source[2]]
        repaired=_repair_role_bullets(generated,source,3)
        self.assertEqual(len(repaired),3)
        self.assertEqual(len(set(repaired)),3)
        self.assertIn(source[1],repaired)
        self.assertIn(source[2],repaired)
        self.assertIn(source[0],repaired)
        self.assertFalse(any(" ," in b for b in repaired))

    def test_matrix_metric_repair_restores_verbatim_originals_before_legacy_audit(self):
        from app.llm_resume_writer import _repair_role_bullets
        from app.ats_audit import _new_metric_findings
        original=["Optimized Spark workloads, reducing processing time by 30% across claims datasets.",
                  "Built Event Hub pipelines for healthcare data.",
                  "Maintained clinical data quality checks using validation rules."]
        edited=["Optimized Spark workloads to reduce processing time by 30% across claims datasets.",
                "Built new claims analytics with a 99% improvement.",
                original[2]]
        result=_repair_role_bullets(edited,original,3)
        self.assertEqual(len(result),3)
        self.assertIn(original[0],result)
        self.assertIn(original[1],result)
        self.assertNotIn("99%"," ".join(result))
        self.assertEqual(_new_metric_findings({"Health":result},
                         {"experience":[{"company":"Health","bullets":original}]},False),[])

    def test_metric_repair_does_not_modify_original_punctuation(self):
        from app.llm_resume_writer import _repair_role_bullets
        from app.ats_audit import _new_metric_findings
        original=["Optimized Spark workloads , reducing processing time by 30%."]
        result=_repair_role_bullets(original,original,1)
        self.assertEqual(result,original)
        self.assertEqual(_new_metric_findings({"Health":result},
                         {"experience":[{"company":"Health","bullets":original}]},False),[])

    def test_skill_cleanup_removes_platform_and_scd_duplicates(self):
        from app.llm_resume_writer import _compact_matrix_skills
        s={"AWS":["AWS Glue","Amazon EMR","AWS"],"Azure":["Azure Data Factory","Microsoft Azure"],
           "Data Warehouse & Modeling":["Star Schema","SCD Type 2"],"Data Modeling":["Slowly Changing Dimensions"],
           "Programming":["Python"]}
        result=_compact_matrix_skills(s)
        self.assertEqual(result["AWS"],["AWS Glue","Amazon EMR"])
        self.assertEqual(result["Azure"],["Azure Data Factory"])
        self.assertNotIn("Data Modeling",result)
        self.assertIn("Slowly Changing Dimensions (SCD Type 2)",result["Data Warehouse & Modeling"])
        self.assertEqual(result["Programming"],["Python"])

    def test_short_recruiter_summary_contract_is_matrix_only(self):
        from app.llm_resume_writer import _summary_contract_violations
        summary=("Senior Data Engineer develops reliable financial data processing applications using Python and SQL. "
                 "Designs cloud pipelines for trading and market data, with automated validation and deployment workflows "
                 "that support analytics and reporting. Builds maintainable transformations and dimensional models across "
                 "financial services, healthcare and retail while collaborating with downstream consumers to deliver "
                 "governed, consistent datasets for operational reporting and analytical applications across distributed cloud environments and data warehouses.")
        self.assertEqual(_summary_contract_violations(summary,matrix_mode=True),[])
        self.assertTrue(_summary_contract_violations(summary))

    def test_second_draft_calls_targeted_patch_and_keeps_other_employers(self):
        from app import llm_resume_writer as writer
        import os,json
        job=SimpleNamespace(title="Engineer",company="Example",description=JD)
        previous={"summary":"Old summary","skills":{"Languages":["Python"]},"experience":[
            {"company":"Finance","bullets":["Strong Python evidence","Weak bullet"]},
            {"company":"Health","bullets":["Healthcare evidence"]}]}
        response={"bullet_replacements":[{"company":"Finance","index":1,"text":"Improved transaction pipeline"}]}
        with patch.dict(os.environ,{"OPENAI_API_KEY":"test-only"}), \
             patch.object(writer,"_call_responses_api",return_value={"output_text":json.dumps(response)}) as api, \
             patch.object(writer,"_summary_contract_violations",return_value=[]), \
             patch.object(writer,"_write_cache"), \
             patch.object(writer,"_normalize_generated_resume",side_effect=lambda x,*a,**k:x):
            result=writer.generate_with_llm(job,audit_feedback={"best_previous_draft":previous,"preserve_full_evidence":["R01"]},
                          coverage_plan={"quality_matrix":MATRIX,"matrix_draft_attempt":2})
        self.assertEqual(api.call_args.kwargs["request_kind"],"matrix_targeted_revision")
        self.assertIn("Strong Python evidence",result["experience"][0]["bullets"])
        self.assertIn("Improved transaction pipeline",result["experience"][0]["bullets"])
        self.assertEqual(result["experience"][1],previous["experience"][1])

    def test_summary_repair_does_not_regenerate_bullets_or_skills(self):
        from app import llm_resume_writer as writer
        import os,json
        job=SimpleNamespace(title="Engineer",company="Example",description=JD)
        initial={"summary":"Too short","skills":{"Languages":["Python"]},
                 "experience":[{"company":"Finance","bullets":["Financial data pipeline"]}]}
        repair={"summary":"Repaired summary."}
        with patch.dict(os.environ,{"OPENAI_API_KEY":"test-only"}), \
             patch.object(writer,"_read_cache",return_value=None), \
             patch.object(writer,"_call_responses_api",side_effect=[
                 {"output_text":json.dumps(initial)},{"output_text":json.dumps(repair)}]) as api, \
             patch.object(writer,"_summary_contract_violations",side_effect=[["too short"],[]]), \
             patch.object(writer,"_write_cache"), \
             patch.object(writer,"_normalize_generated_resume",side_effect=lambda x,*a,**k:x):
            result=writer.generate_with_llm(job,coverage_plan={"quality_matrix":MATRIX})
        self.assertEqual(api.call_count,2)
        self.assertEqual(result["summary"],repair["summary"])
        self.assertIn("Financial data pipeline",result["experience"][0]["bullets"])
        self.assertIn("Python",result["skills"]["Languages"])
        self.assertIn("SUMMARY REPAIR OVERRIDE",api.call_args.kwargs["instructions"])

    def test_first_pass_shortlists_real_work_across_all_employers(self):
        base={"skills":{"Languages":["Python"],"BI":["Power BI"]},
              "experience":[{"company":"Finance","bullets":["Designed financial transaction pipelines using Python"]},
                            {"company":"Healthcare","bullets":["Built Power BI claims dashboards"]},
                            {"company":"Retail","bullets":["Processed POS data with SQL"]}]}
        hints=m.candidate_source_shortlist(MATRIX,base)
        by_id={r["id"]:r for r in hints}
        self.assertEqual(by_id["R01"]["likely_source_bullets"][0]["company"],"Finance")
        self.assertEqual(by_id["R04"]["likely_source_bullets"][0]["company"],"Healthcare")
        self.assertEqual(by_id["R02"]["likely_source_bullets"],[])
        self.assertEqual(by_id["R02"]["literal_skill_candidates"],[])
        self.assertEqual(by_id["R01"]["literal_skill_candidates"],[{"category":"Languages","skill":"Python"}])

    def test_adaptive_revision_rebuilds_low_score_and_patches_near_target(self):
        from app.llm_resume_writer import _matrix_revision_strategy,build_prompt
        prev={"experience":[{"company":"Finance","bullets":["Work"]}],"skills":{"L":["Python"]}}
        feedback={"best_previous_draft":prev,"preserve_full_evidence":["R01"],
                  "previous_ats_score":78,"previous_job_fit":77}
        self.assertEqual(_matrix_revision_strategy(1,feedback),"first_pass")
        self.assertEqual(_matrix_revision_strategy(2,feedback),"full_rewrite")
        self.assertEqual(_matrix_revision_strategy(3,feedback),"full_rewrite")
        real_feedback={**feedback,"preserve_strong_ats":["R01"],"preserve_strong_fit":["R01"]}
        self.assertEqual(_matrix_revision_strategy(2,real_feedback),"targeted_patch")
        self.assertEqual(_matrix_revision_strategy(3,real_feedback),"targeted_patch")
        near={**feedback,"previous_ats_score":94,"previous_job_fit":93,"best_draft_gaps_ranked":[{"id":"R02"}]}
        self.assertEqual(_matrix_revision_strategy(2,near),"targeted_patch")
        self.assertEqual(_matrix_revision_strategy(3,near),"targeted_patch")
        wide={**near,"best_draft_gaps_ranked":[{"id":x} for x in ("R01","R02","R03","R04")]}
        self.assertEqual(_matrix_revision_strategy(2,wide),"full_rewrite")
        job=SimpleNamespace(title="Engineer",company="Example",description=JD)
        p=build_prompt(job,audit_feedback=feedback,coverage_plan={"quality_matrix":MATRIX,"matrix_draft_attempt":2})
        self.assertEqual(p["optimization_strategy"]["mode"],"full_rewrite")
        self.assertEqual(len(p["candidate_source_shortlist"]),len(MATRIX))

    def test_matrix_writer_uses_standalone_consistent_system_prompt(self):
        from app import llm_resume_writer as writer
        import os,json
        job=SimpleNamespace(title="Engineer",company="Example",description=JD)
        raw={"summary":"Good", "skills":{"Languages":["Python"]},
             "experience":[{"company":"Finance","bullets":["Python"]}]}
        with patch.dict(os.environ,{"OPENAI_API_KEY":"test-only"}), \
             patch.object(writer,"_read_cache",return_value=None), \
             patch.object(writer,"_call_responses_api",return_value={"output_text":json.dumps(raw)}) as api, \
             patch.object(writer,"_summary_contract_violations",return_value=[]), \
             patch.object(writer,"_write_cache"), \
             patch.object(writer,"_normalize_generated_resume",side_effect=lambda x,*a,**k:x):
            writer.generate_with_llm(job,coverage_plan={"quality_matrix":MATRIX})
        instructions=api.call_args.kwargs["instructions"]
        self.assertEqual(instructions,writer.MATRIX_WRITER_RULES)
        self.assertNotIn("New tools/services absent from the master may be added",instructions)
        self.assertIn("BEFORE RETURNING JSON",instructions)

    def test_review_citation_repair_preserves_other_grades_and_claims(self):
        from app import llm_resume_writer as writer
        original_findings=findings()
        # Reviewer saw the skill but made a transcription error. The attempt
        # must correct the reference, never elevate a previously missing row.
        original_findings[2]=finding(3,"partial","partial","Financial pipeline phrase typo","Designed and monitored financial transaction pipelines")
        raw=rating(original_findings)
        roles={"Finance":"Designed and monitored financial transaction pipelines"}
        pdf_roles={"Finance":"Financial transaction pipelines"}
        first=m.grade_matrix(MATRIX,raw,PDF,MASTER,roles,pdf_roles,LEGACY)
        corrected=finding(3,"partial","partial","Financial transaction pipelines","Designed and monitored financial transaction pipelines")
        def fake(job,*,profile_contract):
            self.assertEqual(profile_contract["request_kind"],"independent_reference_repair")
            self.assertEqual(len(profile_contract["prompt"]["affected_requirements"]),1)
            self.assertEqual(profile_contract["prompt"]["rendered_pdf_text"],PDF)
            return profile_contract["validate"]({"findings":[corrected]})
        with patch.object(writer,"generate_with_llm",side_effect=fake):
            result=m.repair_review_references(SimpleNamespace(),MATRIX,raw,first,PDF,MASTER,roles,pdf_roles,LEGACY)
        self.assertEqual(result["review_reference_repairs"],["R03"])
        self.assertEqual(result["requirement_matrix"][1],first["requirement_matrix"][1])
        self.assertEqual(result["writing_quality_matrix"],first["writing_quality_matrix"])
        self.assertEqual(result["unsupported_claims"],first["unsupported_claims"])
        self.assertEqual(result["requirement_matrix"][2]["evidence_fit"],"partial")
        elevated={**corrected,"fit":"full"}
        with patch.object(writer,"generate_with_llm",side_effect=lambda job,*,profile_contract:profile_contract["validate"]({"findings":[elevated]})):
            result=m.repair_review_references(SimpleNamespace(),MATRIX,raw,first,PDF,MASTER,roles,pdf_roles,LEGACY)
        self.assertEqual(result,first)

    def test_manual_writer_keeps_evidence_context_and_fixed_domains(self):
        from app.llm_resume_writer import build_prompt
        job=SimpleNamespace(title="Engineer",company="Example",description="Azure and BigQuery")
        p=build_prompt(job,coverage_plan={"quality_matrix":MATRIX})
        self.assertEqual(p["technical_source_policy"]["fidelity_sources"],["master_resume_baseline"])
        self.assertEqual(p["employer_cloud_credibility_policy"]["selected_cloud_by_employer"]["Fidelity Investments"],"AWS")
        self.assertIn("financial/trading/investment",p["matrix_writer_rules"])

if __name__ == "__main__":
    unittest.main()
