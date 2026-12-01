"""JazzHR client tests. HTTP is stubbed."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from ingestion.errors import IngestionError


FEED = """<?xml version="1.0" encoding="utf-8"?>
<jobs>
  <job>
    <status><![CDATA[Open]]></status>
    <title><![CDATA[Software Engineer]]></title>
    <url><![CDATA[https://acme.applytojob.com/apply/abc/Software-Engineer]]></url>
    <city><![CDATA[Chicago]]></city>
    <state><![CDATA[IL]]></state>
    <country><![CDATA[United States]]></country>
    <description><![CDATA[<p>Python required</p>]]></description>
  </job>
  <job>
    <status><![CDATA[Open]]></status>
    <title><![CDATA[Account Executive]]></title>
    <url><![CDATA[https://acme.applytojob.com/apply/def/Account-Executive]]></url>
    <city><![CDATA[Chicago]]></city>
    <state><![CDATA[IL]]></state>
    <country><![CDATA[United States]]></country>
    <description><![CDATA[<p>Quota</p>]]></description>
  </job>
</jobs>
"""

PAGE = """
<html><head>
<script type="application/ld+json">
{"@type":"JobPosting","title":"Software Engineer","datePosted":"2026-11-28"}
</script>
</head></html>
"""


class JazzHrTests(unittest.TestCase):
    def test_keeps_open_jobs_and_dates_only_software_titles(self):
        from ingestion.jazzhr import fetch_jazzhr_jobs

        def fake_get(url, company_name):
            if url.endswith("/jobs/acme"):
                return FEED
            if "Software-Engineer" in url:
                return PAGE
            raise AssertionError(url)

        with patch("ingestion.jazzhr.http_get_text", side_effect=fake_get):
            jobs = fetch_jazzhr_jobs("Acme", "acme")
        self.assertEqual(len(jobs), 2)
        engineer = next(job for job in jobs if job.title == "Software Engineer")
        sales = next(job for job in jobs if job.title == "Account Executive")
        self.assertEqual(engineer.location, "Chicago, IL, United States")
        self.assertIn("Python required", engineer.description)
        self.assertEqual(engineer.posted_date, "2026-11-28")
        self.assertEqual(engineer.url, "https://acme.applytojob.com/apply/abc/Software-Engineer")
        self.assertEqual(sales.posted_date, "")

    def test_http_404_raises(self):
        from ingestion.jazzhr import fetch_jazzhr_jobs

        with patch("ingestion.jazzhr.http_get_text", side_effect=IngestionError("missing")):
            with self.assertRaises(IngestionError):
                fetch_jazzhr_jobs("Missing", "missing")


if __name__ == "__main__":
    unittest.main()
