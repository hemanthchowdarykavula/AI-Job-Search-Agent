import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app import llm_resume_writer as writer, resume_quality_matrix as matrix, manual_job_links as manual

class FlagshipUpgradeTests(unittest.TestCase):
    def test_flagship_configuration_and_fallback(self):
        with patch.dict('os.environ', {}, clear=True):
            body = json.loads(writer._response_request_body(writer.DEFAULT_MODEL, {}))
            self.assertEqual(body['model'], 'gpt-6.3-astra')
            self.assertEqual(body['reasoning']['effort'], 'xhigh')
            self.assertEqual(body['service_tier'], 'default')
            self.assertGreaterEqual(body['max_output_tokens'], 24000)
        with patch.object(writer, '_call_one_model', side_effect=[writer._ModelUnavailable('not enabled'), {'output_text':'{}'}]) as call:
            result = writer._call_responses_api('endpoint','key','gpt-6.3-astra',{},cache_key='key',request_kind='test')
            self.assertEqual(result['_resume_model_fallback'], 'gpt-6.2-astra')
            self.assertEqual(call.call_args_list[1].args[2], 'gpt-6.2-astra')
        self.assertTrue(writer._unavailable_model(404, '{"error":{"code":"model_not_found"}}'))
        self.assertFalse(writer._unavailable_model(429, '{"error":{"code":"rate_limit_exceeded"}}'))
        with patch.object(writer, '_call_one_model', side_effect=RuntimeError('connection error')) as call:
            with self.assertRaises(RuntimeError):
                writer._call_responses_api('endpoint','key','gpt-6.3-astra',{},cache_key='key',request_kind='test')
            self.assertEqual(call.call_count,1)

    def test_rejected_draft_never_locks_unsupported_content(self):
        row={'id':'R01','label':'Python','priority':'required','weight':5,'ats_match':'full','evidence_fit':'full','pdf_evidence':'Python'}
        feedback=matrix.revision_feedback({'passed':False,'requirement_matrix':[row], 'unsupported_claims':[{'pdf_quote':'Unverified work'}]},
            {'summary':'Python','skills':{'Languages':['Python']},'experience':[{'company':'Finance','bullets':['Unverified work']}]})
        self.assertTrue(feedback['previous_draft_rejected'])
        self.assertIsNone(feedback['best_previous_draft'])
        self.assertEqual(feedback['protected_match_anchors'],[])
        self.assertEqual(feedback['preserve_strong_ats'],[])
        self.assertEqual(writer._matrix_revision_strategy(2,feedback),'full_rewrite')
        self.assertEqual(feedback['unsupported_claims_to_remove'][0]['pdf_quote'],'Unverified work')

    def test_compact_revision_keeps_action_queue_and_preserves_anchors(self):
        feedback={'matrix_revision':True,'actionable_supported_gaps':[{'id':'R01'}], 'recheck_previously_unmatched_gaps':[{'id':'R02'}],
                  'best_draft_gaps_ranked':[{'id':'R01'}], 'protected_match_anchors':[{'quote':'Python'}],
                  'prior_attempts':[{'attempt':1,'ats':78,'requirement_review':{'large':'data'}}]}
        prompt=writer._sanitize_audit_feedback(feedback)
        assert prompt['actionable_supported_gaps']==[{'id':'R01'}]
        assert prompt['recheck_previously_unmatched_gaps']==[{'id':'R02'}]
        assert prompt['protected_match_anchors']==[{'quote':'Python'}]
        assert 'requirement_review' not in prompt['prior_attempts'][0]

    def test_same_jd_keeps_existing_resume_when_matrix_changes_and_scores_fall(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); old=root/'previous.pdf'; old.write_bytes(b'old')
            state_file=root/'manual_jobs.json'; url='https://example.com/jobs/123'
            jd='Responsibilities build data pipelines and test applications. Requirements Python and SQL experience. Qualifications bachelor degree.'
            with patch.object(manual,'STATE_FILE',state_file), patch.object(manual,'MANUAL_DIR',root), patch.object(manual,'STATE_DIR',root):
                key=manual.add_links([url])[0]['key']; state=manual._load_state()
                old_audit={'matrix_version':'full_jd_evidence_v6','requirement_matrix':[{'label':'Python','priority':'required','type':'skill'}], 'internal_ats_score':78,'recruiter_fit_score':63}
                state['jobs'][key].update(company='Example',title='Data Engineer',description=jd,description_complete=True,description_usable=True,
                    title_verified=True,company_verified=True,manual_matrix_optimization=True,pdf_path=str(old),resume_path=str(old),ats_audit=old_audit)
                manual._save_state(state)
                new_audit={'matrix_version':'full_jd_evidence_v6','requirement_matrix':[{'label':'SQL','priority':'required','type':'skill'}], 'internal_ats_score':76,'recruiter_fit_score':57}
                with patch.object(manual,'run_shared_resume_pipeline',return_value={'next_action':'READY_TO_APPLY','pdf_path':'new.pdf','resume_path':'new.pdf','ats_audit':new_audit}):
                    row=manual.process_job(key)
                self.assertEqual(row['pdf_path'],str(old))
                self.assertEqual(row['ats_audit']['internal_ats_score'],78)
                self.assertFalse(row['ats_audit']['last_regeneration_matrix_comparable'])
                self.assertEqual(row['ats_audit']['last_regeneration_scores']['recruiter_fit_score'],57)

if __name__=='__main__': unittest.main()
