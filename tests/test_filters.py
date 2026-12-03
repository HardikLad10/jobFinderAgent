"""Filter unit tests — lock the four historical production bugs."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from filtering import (
    FilteredJob,
    apply_survivor_ceiling,
    filter_postings,
    job_identity,
    load_filter_config,
    load_seen_identities,
    mark_results_seen,
    merge_seen_payload,
    save_seen_urls,
)
from ingestion.schema import JobPosting


def _job(
    *,
    title: str = "Software Engineer",
    location: str = "Chicago, IL",
    url: str = "https://example.com/job/1",
    posted_date: str = "2026-08-10T12:00:00+00:00",
    description: str = "Build software.",
    company: str = "Example",
) -> JobPosting:
    return JobPosting(
        title=title,
        company=company,
        location=location,
        posted_date=posted_date,
        url=url,
        description=description,
    )


class FilterHistoricalBugsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = load_filter_config()
        cls.now = datetime(2026, 8, 10, 18, 0, tzinfo=timezone.utc)

    def _kept_urls(self, postings: list[JobPosting]) -> set[str]:
        kept = filter_postings(
            postings,
            filter_config=self.cfg,
            seen_urls=set(),
            now=self.now,
        )
        return {item.posting.url for item in kept}

    def test_bare_remote_eu_dropped(self) -> None:
        """Bug 1: bare `remote` must not admit EU seats."""
        jobs = [
            _job(url="u-eu", location="Remote - Ireland"),
            _job(url="u-us", location="Remote US"),
            _job(url="u-chi", location="Chicago, IL"),
        ]
        kept = self._kept_urls(jobs)
        self.assertNotIn("u-eu", kept)
        self.assertIn("u-us", kept)
        self.assertIn("u-chi", kept)

    def test_comma_in_does_not_match_india(self) -> None:
        """Bug 2: India must not pass via a brittle `, in` token."""
        jobs = [
            _job(url="u-india", location="Bangalore, India"),
            _job(url="u-indy", location="Indianapolis, IN"),
        ]
        kept = self._kept_urls(jobs)
        self.assertNotIn("u-india", kept)
        self.assertIn("u-indy", kept)

    def test_il_token_does_not_match_oakville_manville(self) -> None:
        """Bug 3: ` il ` must not let Oakville, ON through. Manville, NJ is a US city."""
        jobs = [
            _job(url="u-oak", location="Oakville, ON"),
            _job(url="u-man", location="Manville, NJ"),
            _job(url="u-il", location="Naperville, IL"),
        ]
        kept = self._kept_urls(jobs)
        self.assertNotIn("u-oak", kept)
        self.assertIn("u-man", kept)
        self.assertIn("u-il", kept)

    def test_level_only_and_recruiter_titles_dropped(self) -> None:
        """Bug 4: level-only / recruiter–non-SWE titles must not reach Claude."""
        jobs = [
            _job(url="u-entry", title="Entry Level Lot Attendant"),
            _job(url="u-newgrad", title="New Grad Automotive Detailer"),
            _job(
                url="u-rec",
                title="Technical Recruiter, Software Engineering",
            ),
            _job(url="u-swe", title="Software Engineer, New Grad"),
        ]
        kept = self._kept_urls(jobs)
        self.assertNotIn("u-entry", kept)
        self.assertNotIn("u-newgrad", kept)
        self.assertNotIn("u-rec", kept)
        self.assertIn("u-swe", kept)

    def test_fde_and_ai_engineer_kept_solutions_engineer_dropped(self) -> None:
        """FDE / AI Engineer / intern variants in; Solutions Engineer out."""
        jobs = [
            _job(url="u-fde", title="Forward Deployed Engineer"),
            _job(url="u-fde-intern", title="FDE Intern"),
            _job(url="u-ai-fde", title="AI Forward Deployed Engineer"),
            _job(url="u-ai", title="AI Engineer"),
            _job(url="u-ai-intern", title="AI Engineer Intern"),
            _job(url="u-aiml", title="AI/ML Engineer, New Grad"),
            _job(url="u-se", title="Solutions Engineer"),
            _job(url="u-sa", title="Solutions Architect"),
            _job(url="u-train", title="Training Coordinator"),
        ]
        kept = self._kept_urls(jobs)
        self.assertEqual(
            kept,
            {
                "u-fde",
                "u-fde-intern",
                "u-ai-fde",
                "u-ai",
                "u-ai-intern",
                "u-aiml",
            },
        )

    def test_hub_locations_kept_and_lookalikes_dropped(self) -> None:
        """Bay Area, Seattle, NYC, Boston, and other US cities pass. Non-US lookalikes do not."""
        keep = [
            ("k-sf", "San Francisco, CA"),
            ("k-ssf", "South San Francisco, CA"),
            ("k-mv", "Mountain View, CA"),
            ("k-sea", "Seattle, WA"),
            ("k-bel", "Bellevue, WA"),
            ("k-ny", "New York, NY"),
            ("k-nyny", "New York, New York"),
            ("k-nyc", "New York City, NY"),
            ("k-bk", "Brooklyn, NY"),
            ("k-bos", "Boston, MA"),
            ("k-cam", "Cambridge, MA"),
            ("k-chi", "Chicago, IL"),
            ("k-remote", "Remote US"),
            ("k-albany", "Albany, New York"),
            ("k-tampa", "Tampa Bay Area, FL"),
            ("k-la", "Los Angeles, CA"),
            ("k-jc", "Jersey City, NJ"),
            ("k-aus", "Austin, TX"),
            ("k-austin-name", "Austin, Texas"),
            ("k-denver", "Denver, Colorado"),
            ("k-portland", "Portland, OR"),
            ("k-wayne", "Fort Wayne, IN"),
            ("k-boise", "Boise, ID"),
        ]
        drop = [
            ("d-uk", "Cambridge, United Kingdom"),
            ("d-ie", "Remote - Ireland"),
            ("d-india", "Bangalore, India"),
            ("d-ro", "Remote, Bucharest, Bucharest, Romania"),
            ("d-gr", "Greece (Remote)"),
            ("d-ng", "Lagos, LA, Nigeria"),
            ("d-ph", "Remote, Davao (Region XI), Philippines"),
        ]
        jobs = [
            _job(url=url, location=location) for url, location in keep + drop
        ]
        kept = self._kept_urls(jobs)
        self.assertEqual(kept, {url for url, _location in keep})

    def test_sr_and_fellowship_titles_dropped_engineer_ii_kept(self) -> None:
        jobs = [
            _job(url="u-sr-dot", title="Sr. Software Engineer"),
            _job(url="u-sr-space", title="Sr Software Engineer"),
            _job(url="u-hs", title="High School Fellowship, Software Engineering"),
            _job(url="u-ii", title="Software Engineer II"),
            _job(url="u-swe", title="Software Engineer"),
        ]
        kept = self._kept_urls(jobs)
        self.assertEqual(kept, {"u-ii", "u-swe"})

    def test_swe_does_not_match_inside_a_word(self) -> None:
        """'swe' inside 'Roswell' let a budtender job reach Opus (2026-12-03)."""
        jobs = [
            _job(
                title="Budtender Part Time (R. Greenleaf) - Roswell, NM",
                url="u-budtender",
            )
        ]
        kept = filter_postings(jobs, filter_config=self.cfg, seen_urls=set(), now=self.now)
        self.assertEqual(kept, [])

    def test_swe_still_matches_as_a_word(self) -> None:
        jobs = [
            _job(title="SWE Intern", url="u-swe-intern"),
            _job(title="Software Engineer (SWE II)", url="u-swe-ii"),
        ]
        self.assertEqual(self._kept_urls(jobs), {"u-swe-intern", "u-swe-ii"})

    def test_short_exclude_token_still_matches_inside_a_word(self) -> None:
        cfg = dict(self.cfg)
        cfg["title_exclude_any"] = list(cfg.get("title_exclude_any", [])) + ["lead"]
        jobs = [_job(title="Software Engineer Team Leader", url="u-leader")]
        kept = filter_postings(jobs, filter_config=cfg, seen_urls=set(), now=self.now)
        self.assertEqual(kept, [])

    def test_same_role_posted_under_several_urls_is_kept_once(self) -> None:
        """Lever clones of one seat must not each reach Claude or the email."""
        jobs = [
            _job(
                title="AI Engineer",
                company="Provectus",
                location="New York",
                url="https://jobs.lever.co/provectus/a",
            ),
            _job(
                title="AI Engineer",
                company="Provectus",
                location="New York",
                url="https://jobs.lever.co/provectus/b",
            ),
            _job(
                title="AI Engineer.",
                company="provectus",
                location="new york",
                url="https://jobs.lever.co/provectus/c",
            ),
            _job(
                title="AI Engineer",
                company="Provectus",
                location="Austin, TX",
                url="https://jobs.lever.co/provectus/austin",
            ),
        ]
        kept = filter_postings(
            jobs,
            filter_config=self.cfg,
            seen_urls=set(),
            now=self.now,
        )
        self.assertEqual(
            [item.posting.url for item in kept],
            [
                "https://jobs.lever.co/provectus/a",
                "https://jobs.lever.co/provectus/austin",
            ],
        )
        self.assertEqual(
            kept[0].alias_urls,
            (
                "https://jobs.lever.co/provectus/b",
                "https://jobs.lever.co/provectus/c",
            ),
        )

    def test_a_seen_role_drops_a_brand_new_url(self) -> None:
        jobs = [
            _job(
                title="AI Engineer",
                company="Provectus",
                location="New York",
                url="https://jobs.lever.co/provectus/new",
            )
        ]
        kept = filter_postings(
            jobs,
            filter_config=self.cfg,
            seen_urls=set(),
            seen_identities={
                job_identity("Provectus", "AI Engineer", "New York")
            },
            now=self.now,
        )
        self.assertEqual(kept, [])


class SeenRecordTest(unittest.TestCase):
    def test_email_records_the_role_and_its_clone_urls(self) -> None:
        urls: set[str] = set()
        identities: set[str] = set()
        result = type(
            "Result",
            (),
            {
                "fit": "strong",
                "url": "https://jobs.lever.co/provectus/a",
                "alias_urls": ("https://jobs.lever.co/provectus/b",),
                "company": "Provectus",
                "title": "AI Engineer",
                "location": "New York",
            },
        )()
        mark_results_seen([result], email_sent=False, urls=urls, identities=identities)
        self.assertEqual(urls, set())
        mark_results_seen([result], email_sent=True, urls=urls, identities=identities)
        self.assertEqual(
            urls,
            {
                "https://jobs.lever.co/provectus/a",
                "https://jobs.lever.co/provectus/b",
            },
        )
        self.assertEqual(
            identities,
            {job_identity("Provectus", "AI Engineer", "New York")},
        )

    def test_merge_unions_urls_from_overlapping_runs(self) -> None:
        merged = merge_seen_payload(
            {
                "urls": ["https://example.com/a"],
                "identities": [{"identity": "acme|one|ny", "seen_at": "2026-12-01"}],
            },
            {"urls": ["https://example.com/b"]},
        )
        self.assertEqual(
            merged["urls"],
            ["https://example.com/a", "https://example.com/b"],
        )
        self.assertEqual(
            merged["identities"],
            [{"identity": "acme|one|ny", "seen_at": "2026-12-01"}],
        )

    def test_merge_keeps_later_seen_at(self) -> None:
        merged = merge_seen_payload(
            {"urls": [], "identities": [{"identity": "acme|one|ny", "seen_at": "2026-11-01"}]},
            {"urls": [], "identities": [{"identity": "acme|one|ny", "seen_at": "2026-12-02"}]},
        )
        self.assertEqual(
            merged["identities"],
            [{"identity": "acme|one|ny", "seen_at": "2026-12-02"}],
        )


class SeenMergePruneTest(unittest.TestCase):
    def test_merge_drops_identities_past_the_cutoff(self) -> None:
        merged = merge_seen_payload(
            {"urls": [], "identities": []},
            {"urls": [], "identities": [{"identity": "old|seat|ny", "seen_at": "2026-10-01"}]},
            now=datetime(2026, 12, 31, tzinfo=timezone.utc),
        )
        self.assertNotIn("identities", merged)


class SeenIdentityAgeTest(unittest.TestCase):
    """A seen seat blocks reposts for 30 days, then a reopened role can be emailed."""

    now = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
    identity = job_identity("Provectus", "AI Engineer", "New York")

    def _store(self, seen_at: str) -> Path:
        path = Path(tempfile.mkdtemp()) / "seen_jobs.json"
        path.write_text(
            json.dumps({"urls": [], "identities": [{"identity": self.identity, "seen_at": seen_at}]}),
            encoding="utf-8",
        )
        return path

    def test_identity_older_than_30_days_is_forgotten(self) -> None:
        path = self._store("2026-11-30")  # 31 days before now
        self.assertEqual(load_seen_identities(path, now=self.now), set())

    def test_identity_within_30_days_drops_new_url(self) -> None:
        path = self._store("2026-12-02")  # 29 days before now
        identities = load_seen_identities(path, now=self.now)
        self.assertEqual(identities, {self.identity})
        jobs = [
            _job(
                title="AI Engineer",
                company="Provectus",
                location="New York",
                url="https://jobs.lever.co/provectus/new",
                posted_date="2026-12-30T12:00:00+00:00",
            )
        ]
        kept = filter_postings(
            jobs,
            filter_config=load_filter_config(),
            seen_urls=set(),
            seen_identities=identities,
            now=self.now,
        )
        self.assertEqual(kept, [])

    def test_plain_string_identity_is_read_as_seen_today(self) -> None:
        path = Path(tempfile.mkdtemp()) / "seen_jobs.json"
        path.write_text(json.dumps({"urls": [], "identities": [self.identity]}), encoding="utf-8")
        self.assertEqual(load_seen_identities(path, now=self.now), {self.identity})

    def test_save_stamps_new_identity_and_drops_expired(self) -> None:
        path = self._store("2026-11-01")
        save_seen_urls({"u"}, path, identities={"new|seat|chicago"}, now=self.now)
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(
            data["identities"],
            [{"identity": "new|seat|chicago", "seen_at": "2026-12-31"}],
        )


class SurvivorCeilingTest(unittest.TestCase):
    def test_keeps_newest_first(self) -> None:
        jobs = [
            FilteredJob(
                posting=_job(url="old", posted_date="2026-08-01T00:00:00+00:00"),
                sponsorship_flag="none_found",
            ),
            FilteredJob(
                posting=_job(url="new", posted_date="2026-08-10T00:00:00+00:00"),
                sponsorship_flag="none_found",
            ),
            FilteredJob(
                posting=_job(url="mid", posted_date="2026-08-05T00:00:00+00:00"),
                sponsorship_flag="none_found",
            ),
        ]
        kept, dropped = apply_survivor_ceiling(jobs, max_survivors=2)
        self.assertEqual(dropped, 1)
        self.assertEqual([j.posting.url for j in kept], ["new", "mid"])


if __name__ == "__main__":
    unittest.main()
