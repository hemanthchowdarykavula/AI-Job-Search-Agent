"""Shared manual-link extraction contracts across career portals."""
import json
import unittest
from unittest.mock import patch

from app import ats_resolver as resolver, jd_finalizer as finalizer, manual_job_links as manual

JD = ("Responsibilities: Analyze requirements, design data models, program and test data pipelines. "
      "You will monitor production data workflows and document installation and maintenance procedures. "
      "We’d love to hear from people with experience in Python, SQL, cloud platforms and collaboration. "
      "Preferred qualifications: software engineering, Git and cross-functional teams.\n") * 5
JD = JD.strip()
NOISE = ("window.__INITIAL_STATE__ = { career_search: 'requirements skills experience' };" * 4000)

def posting(url, title="Data Engineer", description=JD):
    return {"@type": "JobPosting", "url": url, "title": title,
            "description": description, "hiringOrganization": {"name": "Acme"}}

def page(nodes, body=""):
    return "<html><head><script type='application/ld+json'>" + json.dumps(nodes) + "</script></head><body>" + body + "</body></html>"

class ExtractionIntegrityTests(unittest.TestCase):
    def test_complete_job_without_schema_identifier_across_providers(self):
        for url in (
            "https://apply.acme.com/careers/job/481082556515",
            "https://boards.greenhouse.io/acme/jobs/1234567",
            "https://acme.wd1.myworkdayjobs.com/en-US/External/job/US/Data-Engineer_R12345",
            "https://jobs.lever.co/acme/9f4bacdf-98a7-42f6-9a0a-785df3bdbe55",
            "https://jobs.ashbyhq.com/acme/9f4bacdf-98a7-42f6-9a0a-785df3bdbe55",
            "https://careers.acme.com/job/1234567",
        ):
            with self.subTest(url=url):
                html = page(posting(url),'<a href="https://acme.eightfold.ai/careers?domain=acme.com">Home</a><script>'+NOISE+'</script>')
                with patch.object(manual, "_fetch_public_page", return_value=html), \
                     patch.object(manual,"resolve_original_ats", side_effect=lambda job:job), \
                     patch.object(manual,"resolve_full_jd", side_effect=lambda job:job):
                    got=manual.fetch_manual_job(url+"?utm_source=testing")
                self.assertEqual(got["description"], JD)
                self.assertEqual(got["original_url"],url+"?utm_source=testing")
                self.assertTrue(got["description_complete"])
                self.assertTrue(got["company_verified"])

    def test_branded_eightfold_without_identifier_short_circuits(self):
        url="https://apply.acme.com/careers/job/481082556515?hl=en"
        html=page(posting(url),'<a href="https://acme.eightfold.ai/careers?domain=acme.com">Home</a>'+NOISE)
        with patch.object(manual,"_fetch_public_page",return_value=html), \
             patch.object(manual,"resolve_original_ats") as resolve, \
             patch.object(manual,"resolve_full_jd") as finish:
            job=manual.fetch_manual_job(url)
        self.assertEqual(job["ats_provider"],"eightfold")
        self.assertEqual(job["original_url"],url)
        self.assertEqual(job["description"],JD)
        resolve.assert_not_called()
        finish.assert_not_called()

    def test_structured_description_beats_long_page_shell(self):
        html=page(posting("https://example.com/job/123456"),NOISE)
        self.assertEqual(finalizer._best_resolved_description(html),JD)
        self.assertFalse(finalizer._looks_like_complete_jd(NOISE))
        self.assertFalse(finalizer._looks_like_usable_jd(NOISE))

    def test_actual_jd_panel_beats_unrelated_html(self):
        html='<html><body><div id="panel-jd">'+JD+'</div><script>'+NOISE+'</script><div>'+NOISE+'</div></body></html>'
        self.assertEqual(finalizer._best_resolved_description(html),JD)

    def test_oversized_unstructured_page_is_not_jd(self):
        self.assertEqual(finalizer._best_resolved_description("<html><body>"+NOISE+"</body></html>"),"")

    def test_multiple_postings_matched_by_exact_route_not_length(self):
        url="https://example.com/job/123456"
        html=page([posting(url),posting("https://example.com/job/654321",title="Different job",description=JD*3)])
        self.assertEqual(manual._jsonld_metadata(html,url)["title"],"Data Engineer")
        self.assertEqual(finalizer._best_resolved_description(html),"")
        with patch.object(manual,"_fetch_public_page",return_value=html):
            job=manual.fetch_manual_job(url)
        self.assertEqual(job["description"],JD)
        self.assertEqual(job["original_url"],url)

    def test_query_based_identity_not_interchangeable(self):
        self.assertTrue(resolver.same_posting_route("https://example.com/careers?pid=123&src=x","https://example.com/careers?pid=123"))
        self.assertFalse(resolver.same_posting_route("https://example.com/careers?pid=123","https://example.com/careers?pid=234"))

    def test_branded_eightfold_preserves_direct_route(self):
        url="https://apply.acme.com/careers/job/481082556515"
        with patch.object(resolver,"_fetch",return_value='<a href="https://acme.eightfold.ai/careers">Home</a>'):
            job=resolver.resolve_original_ats({"url":url,"manual_link":True})
        self.assertEqual(job["original_url"],url)
        self.assertEqual(job["ats_provider"],"eightfold")

    def test_related_roles_and_landing_pages_not_followed(self):
        url="https://careers.acme.com/job/1234567"
        html='<a href="https://acme.eightfold.ai/careers">Home</a><a href="https://acme.eightfold.ai/careers/job/7654321">Related job</a>'
        with patch.object(resolver, "_fetch",return_value=html):
            job=resolver.resolve_original_ats({"url":url,"manual_link":True})
        self.assertEqual(job["original_url"],url)

    def test_direct_career_landing_is_not_a_posting(self):
        with patch.object(manual,"_fetch_public_page") as fetch:
            got=manual.fetch_manual_job("https://acme.eightfold.ai/careers?domain=acme.com")
        self.assertTrue(got["invalid_job_link"])
        fetch.assert_not_called()
