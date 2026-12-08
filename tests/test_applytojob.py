"""applytojob.com (JazzHR careers page) client and probe tests. HTTP is stubbed."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

LIST = """
<html><title>Acme - Career Page</title>
<ul class="list-group">
  <li class="list-group-item">
    <h4 class="list-group-item-heading">
      <a href="https://acme.applytojob.com/apply/kFcH1sShyV/Software-Engineer">Software Engineer</a>
    </h4>
    <ul class="list-inline list-group-item-text">
      <li><i class="fa fa-map-marker"></i>Chicago, IL</li>
    </ul>
  </li>
  <li class="list-group-item">
    <h4 class="list-group-item-heading">
      <a href="/apply/heR6Myz05p/Account-Executive">Account Executive</a>
    </h4>
    <ul class="list-inline list-group-item-text">
      <li><i class="fa fa-map-marker"></i>Remote</li>
    </ul>
  </li>
  <a href="https://acme.applytojob.com/apply/kFcH1sShyV/Software-Engineer">Apply</a>
  <a href="https://acme.applytojob.com/apply/">View All Jobs</a>
</ul>
</html>
"""

PAGE = """
<html><script type="application/ld+json">
{"@context":"http://schema.org","@type":"JobPosting","title":"Software Engineer",
 "description":"<p>Python required</p>","datePosted":"2026-11-28",
 "jobLocation":{"@type":"Place","address":{"addressLocality":"Chicago","addressRegion":"IL","addressCountry":"US"}}}
</script></html>
"""

# jazzhr.com/job-seekers, where an unknown subdomain is redirected.
NOT_A_BOARD = '<html><a href="https://www.jazzhr.com/apply/">Apply</a></html>'


def _load_discover():
    path = Path(__file__).resolve().parents[1] / "scripts" / "discover_ats.py"
    spec = importlib.util.spec_from_file_location("discover_ats_for_tests", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ApplyToJobClientTests(unittest.TestCase):
    def test_dedupes_links_and_reads_software_pages(self):
        from ingestion.applytojob import fetch_applytojob_jobs

        def fake_get(url, company_name):
            if url == "https://acme.applytojob.com/apply":
                return LIST
            if url == "https://acme.applytojob.com/apply/kFcH1sShyV/Software-Engineer":
                return PAGE
            raise AssertionError(url)

        with patch("ingestion.applytojob.http_get_text", side_effect=fake_get):
            jobs = fetch_applytojob_jobs("Acme", "acme")
        self.assertEqual([job.title for job in jobs], ["Software Engineer", "Account Executive"])
        engineer, sales = jobs
        self.assertEqual(engineer.posted_date, "2026-11-28")
        self.assertEqual(engineer.location, "Chicago, IL, US")
        self.assertIn("Python required", engineer.description)
        self.assertEqual(engineer.url, "https://acme.applytojob.com/apply/kFcH1sShyV/Software-Engineer")
        # Non-software titles get no detail fetch, but keep the list row's location.
        self.assertEqual(sales.location, "Remote")
        self.assertEqual(sales.posted_date, "")
        self.assertEqual(sales.description, "")
        self.assertEqual(sales.url, "https://acme.applytojob.com/apply/heR6Myz05p/Account-Executive")

    def test_detail_failure_keeps_list_fields(self):
        from ingestion.applytojob import fetch_applytojob_jobs
        from ingestion.errors import IngestionError

        def fake_get(url, company_name):
            if url == "https://acme.applytojob.com/apply":
                return LIST
            raise IngestionError("boom")

        with patch("ingestion.applytojob.http_get_text", side_effect=fake_get):
            jobs = fetch_applytojob_jobs("Acme", "acme")
        self.assertEqual(jobs[0].location, "Chicago, IL")
        self.assertEqual(jobs[0].posted_date, "")

    def test_redirect_page_has_no_jobs(self):
        from ingestion.applytojob import list_jobs

        self.assertEqual(list_jobs(NOT_A_BOARD, "zzqx"), [])

    def test_registered_in_runner(self):
        from ingestion.applytojob import fetch_applytojob_jobs
        from ingestion.runner import FETCHERS

        self.assertIs(FETCHERS["applytojob"], fetch_applytojob_jobs)


class ApplyToJobProbeTests(unittest.TestCase):
    def setUp(self):
        self.discover = _load_discover()

    def test_hit_counts_unique_jobs(self):
        with patch.object(self.discover, "http_get_text", return_value=(200, LIST)):
            self.assertEqual(
                self.discover.try_applytojob("acme"), (True, 2, "Software Engineer")
            )

    def test_redirected_unknown_subdomain_is_a_miss(self):
        with patch.object(self.discover, "http_get_text", return_value=(200, NOT_A_BOARD)):
            self.assertEqual(self.discover.try_applytojob("zzqx"), (False, 0, None))

    def test_404_is_a_miss(self):
        with patch.object(self.discover, "http_get_text", return_value=(404, "")):
            self.assertEqual(self.discover.try_applytojob("acme"), (False, 0, None))

    def test_runs_right_after_the_jazzhr_feed(self):
        names = [name for name, _ in self.discover.PROBES]
        self.assertEqual(names.index("applytojob"), names.index("jazzhr") + 1)


if __name__ == "__main__":
    unittest.main()
