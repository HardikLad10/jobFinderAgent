"""Jobvite client tests. HTTP is stubbed."""

from __future__ import annotations

import unittest
from unittest.mock import patch

LIST = """
<html><title>Acme Careers</title>
<a href="/acme/job/o4SaAfwq">Software Engineer</a>
<a href="/acme/job/o4SaAfwq">Software Engineer</a>
<a href="/acme/job/zzSales01">Account Executive</a>
</html>
"""

PAGE = """
<html><script type="application/ld+json">
{"@type":"JobPosting","title":"Software Engineer","description":"<p>Python required</p>","datePosted":"2026-11-28",
 "jobLocation":{"address":{"addressLocality":"Chicago","addressRegion":"IL","addressCountry":"US"}}}
</script></html>
"""


class JobviteTests(unittest.TestCase):
    def test_dedupes_links_and_reads_software_pages(self):
        from ingestion.jobvite import fetch_jobvite_jobs

        def fake_get(url, company_name):
            if url.endswith("/acme/jobs"):
                return LIST
            if url.endswith("/job/o4SaAfwq"):
                return PAGE
            raise AssertionError(url)

        with patch("ingestion.jobvite.http_get_text", side_effect=fake_get):
            jobs = fetch_jobvite_jobs("Acme", "acme")
        self.assertEqual([job.title for job in jobs], ["Software Engineer", "Account Executive"])
        engineer = jobs[0]
        self.assertEqual(engineer.posted_date, "2026-11-28")
        self.assertEqual(engineer.location, "Chicago, IL, US")
        self.assertIn("Python required", engineer.description)
        self.assertEqual(engineer.url, "https://jobs.jobvite.com/acme/job/o4SaAfwq")
        self.assertEqual(jobs[1].posted_date, "")
        self.assertEqual(jobs[1].description, "")

    def test_reads_title_outside_the_view_job_link(self):
        from ingestion.jobvite import _list_jobs

        page = """
        <div class="jv-featured-job">
          <div class="jv-featured-job-title">Software Engineer</div>
          <a href="/acme/job/oOoHAfwd">View Job &rarr;</a>
        </div>
        <div class="jv-featured-job">
          <a href="/acme/job/oDS7zfwV">
            <div class="jv-featured-job-title">Backend Engineer</div>
          </a>
        </div>
        """
        self.assertEqual(
            _list_jobs(page, "acme"),
            [("oOoHAfwd", "Software Engineer"), ("oDS7zfwV", "Backend Engineer")],
        )


if __name__ == "__main__":
    unittest.main()
