# JazzHR and Jobvite Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add JazzHR and Jobvite as two more public career-site sources, then probe the unresolved US company names so the morning search can pick up boards in the cities it already allows.

**Architecture:** JazzHR is one XML feed per company. The feed has the title, city, state, country, and description, and no posted date, so a software-looking title gets one extra job-page fetch for `datePosted`. Jobvite is one HTML list page per company. A software-looking title gets one extra job page, and the date, location, and description come from that page's schema.org `JobPosting` block. Discovery reuses `scripts/discover_ats.py` against the unresolved US names only. The existing location filter is not edited. The morning cron does not change until a later merge is committed and the user asks for a push.

**Tech Stack:** Python 3, stdlib `urllib` and `xml.etree.ElementTree`, `unittest`.

## Global Constraints

- Workable, SmartRecruiters, and Recruitee stay as they are. Do not re-probe them.
- UltiPro, Workday, SuccessFactors, and iCIMS stay out.
- Location filtering stays the current rule. Do not add or remove cities. `config/filters.json` `location_include_any` already has the 89 place names, and `filtering/_us_state_hit` already accepts every US state name and postal abbreviation. JazzHR joins `city, state, country`. Jobvite uses the job page's locality, region, and country. Both strings then go through that existing filter.
- A JazzHR HTTP 404 is a miss. A JazzHR HTTP 200 with zero `<job>` elements is a miss.
- A Jobvite page is a hit only when it contains at least one `/{slug}/job/{id}` link. The Jobvite help page returns HTTP 200 and is a miss.
- One list call per board. A detail call only when the title matches the SmartRecruiters hint list in `ingestion/smartrecruiters.py`.
- A missing or unreadable posted date is kept. That is the existing freshness rule. Do not invent a date from the feed's `lastBuildDate`.
- Probe unresolved names from `config/companies.discovered.builtin_us.json` only. One process, 24 workers, one ATS at a time. Write the output JSON only when that process exits.
- Merge a board only when it is new, has at least one job, is under 1000 jobs, and is not a sample, test, consulting, or staffing name. Do not merge during the probe task.
- Do not call Claude. Do not pass `--send-email` or `--mark-seen`. Do not run `run_pipeline.py` in this plan.
- Do not push. Do not open a pull request.

---

## File structure

- Create `ingestion/jazzhr.py` — parse one JazzHR XML feed and, for a software-looking title, read `datePosted` from the job page.
- Create `tests/test_jazzhr.py` — stubbed HTTP tests.
- Create `ingestion/jobvite.py` — parse one Jobvite HTML list and, for a software-looking title, read the job page JSON-LD.
- Create `tests/test_jobvite.py` — stubbed HTTP tests.
- Modify `ingestion/runner.py` — register `jazzhr` and `jobvite`.
- Modify `scripts/discover_ats.py` — add `try_jazzhr` and `try_jobvite`. The probes are a separate task and are not run inside the client tasks.

---

### Task 1: JazzHR client

**Files:**
- Create: `ingestion/jazzhr.py`
- Create: `tests/test_jazzhr.py`
- Modify: `ingestion/runner.py`

**Interfaces:**
- Consumes: `ingestion.http.get_json` is not used. Use `urllib.request` the same way `ingestion/http.py` does, with `User-Agent: jobFinderAgent/0.1` and a 30 second timeout. HTTP errors become `ingestion.errors.IngestionError`.
- Consumes: `SWE_TITLE_HINTS` from `ingestion.smartrecruiters`.
- Produces: `fetch_jazzhr_jobs(company_name: str, board_token: str) -> list[JobPosting]` registered as `FETCHERS["jazzhr"]`.

- [ ] **Step 1: Write the failing test**

```python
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
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python3 -m unittest tests.test_jazzhr -v`

Expected: FAIL with `ModuleNotFoundError: No module named 'ingestion.jazzhr'`

- [ ] **Step 3: Write the client and register it**

`ingestion/jazzhr.py`:

```python
"""JazzHR public XML feed.

GET https://app.jazz.co/feeds/export/jobs/{board_token}

The feed has title, location, and description. It has no posted date.
datePosted is read from the job page only for software-looking titles.
"""

from __future__ import annotations

import logging
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

from ingestion.errors import IngestionError
from ingestion.schema import JobPosting
from ingestion.smartrecruiters import SWE_TITLE_HINTS
from ingestion.textutil import html_to_text

logger = logging.getLogger(__name__)

FEED_URL = "https://app.jazz.co/feeds/export/jobs/{board_token}"
_DATE_RE = re.compile(r'"datePosted"\s*:\s*"([^"]+)"')


def http_get_text(url: str, company_name: str) -> str:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "jobFinderAgent/0.1", "Accept": "*/*"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise IngestionError(f"{company_name}: HTTP {exc.code} for {url}") from exc
    except urllib.error.URLError as exc:
        raise IngestionError(f"{company_name}: request failed for {url}: {exc.reason}") from exc


def _text(node: ET.Element, tag: str) -> str:
    child = node.find(tag)
    return (child.text or "").strip() if child is not None else ""


def _location(job: ET.Element) -> str:
    parts = [_text(job, "city"), _text(job, "state"), _text(job, "country")]
    return ", ".join(part for part in parts if part)


def _wants_date(title: str) -> bool:
    folded = title.casefold()
    return any(hint in folded for hint in SWE_TITLE_HINTS)


def _posted_date(url: str, company_name: str) -> str:
    try:
        page = http_get_text(url, company_name)
    except IngestionError as exc:
        logger.warning("%s: JazzHR date failed: %s", company_name, exc)
        return ""
    match = _DATE_RE.search(page)
    return match.group(1).strip() if match else ""


def fetch_jazzhr_jobs(company_name: str, board_token: str) -> list[JobPosting]:
    feed = http_get_text(FEED_URL.format(board_token=board_token), company_name)
    try:
        root = ET.fromstring(feed)
    except ET.ParseError as exc:
        raise IngestionError(f"{company_name}: JazzHR XML did not parse") from exc
    postings: list[JobPosting] = []
    for job in root.findall("job"):
        if _text(job, "status").casefold() not in {"", "open"}:
            continue
        title = _text(job, "title")
        url = _text(job, "url")
        if not title or not url:
            continue
        posted = _posted_date(url, company_name) if _wants_date(title) else ""
        postings.append(
            JobPosting(
                title=title,
                company=company_name,
                location=_location(job),
                posted_date=posted,
                url=url,
                description=html_to_text(_text(job, "description")),
            )
        )
    return postings
```

In `ingestion/runner.py`, import `fetch_jazzhr_jobs` and add `"jazzhr": fetch_jazzhr_jobs` to `FETCHERS` after `rippling`.

- [ ] **Step 4: Run the test to verify it passes**

Run: `python3 -m unittest tests.test_jazzhr -v`

Expected: `OK`

- [ ] **Step 5: Commit**

```bash
git add ingestion/jazzhr.py tests/test_jazzhr.py ingestion/runner.py
git commit -m "Add a JazzHR job-board client that reads the public XML feed."
```

---

### Task 2: Jobvite client

**Files:**
- Create: `ingestion/jobvite.py`
- Create: `tests/test_jobvite.py`
- Modify: `ingestion/runner.py`

**Interfaces:**
- Consumes: `http_get_text` copied locally, same timeout and error behavior as Task 1. `SWE_TITLE_HINTS` from `ingestion.smartrecruiters`.
- Produces: `fetch_jobvite_jobs(company_name: str, board_token: str) -> list[JobPosting]` registered as `FETCHERS["jobvite"]`.

- [ ] **Step 1: Write the failing test**

```python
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


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python3 -m unittest tests.test_jobvite -v`

Expected: FAIL with `ModuleNotFoundError: No module named 'ingestion.jobvite'`

- [ ] **Step 3: Write the client and register it**

`ingestion/jobvite.py`:

```python
"""Jobvite public career pages.

List: GET https://jobs.jobvite.com/{board_token}/jobs
Detail: GET https://jobs.jobvite.com/{board_token}/job/{id}

The list is HTML. Date, location, and description come from the job page
JSON-LD, and only for software-looking titles.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request

from ingestion.errors import IngestionError
from ingestion.schema import JobPosting
from ingestion.smartrecruiters import SWE_TITLE_HINTS
from ingestion.textutil import html_to_text

logger = logging.getLogger(__name__)

LIST_URL = "https://jobs.jobvite.com/{board_token}/jobs"
DETAIL_URL = "https://jobs.jobvite.com/{board_token}/job/{job_id}"


def http_get_text(url: str, company_name: str) -> str:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "jobFinderAgent/0.1", "Accept": "text/html,*/*"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise IngestionError(f"{company_name}: HTTP {exc.code} for {url}") from exc
    except urllib.error.URLError as exc:
        raise IngestionError(f"{company_name}: request failed for {url}: {exc.reason}") from exc


def _wants_detail(title: str) -> bool:
    folded = title.casefold()
    return any(hint in folded for hint in SWE_TITLE_HINTS)


def _list_jobs(html: str, board_token: str) -> list[tuple[str, str]]:
    pattern = re.compile(
        rf'href="/{re.escape(board_token)}/job/([A-Za-z0-9]+)"[^>]*>([^<]*)'
    )
    seen: set[str] = set()
    jobs: list[tuple[str, str]] = []
    for job_id, title in pattern.findall(html):
        if job_id in seen:
            continue
        seen.add(job_id)
        jobs.append((job_id, title.strip() or job_id))
    return jobs


def _job_posting(page: str) -> dict:
    for block in re.findall(
        r'<script type="application/ld\+json">(.*?)</script>', page, re.S
    ):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return data
    return {}


def _location(posting: dict) -> str:
    place = posting.get("jobLocation")
    if isinstance(place, list):
        place = place[0] if place else {}
    if not isinstance(place, dict):
        return ""
    address = place.get("address") if isinstance(place.get("address"), dict) else {}
    parts = [
        str(address.get("addressLocality") or "").strip(),
        str(address.get("addressRegion") or "").strip(),
        str(address.get("addressCountry") or "").strip(),
    ]
    return ", ".join(part for part in parts if part)


def fetch_jobvite_jobs(company_name: str, board_token: str) -> list[JobPosting]:
    html = http_get_text(LIST_URL.format(board_token=board_token), company_name)
    postings: list[JobPosting] = []
    for job_id, title in _list_jobs(html, board_token):
        url = DETAIL_URL.format(board_token=board_token, job_id=job_id)
        location = ""
        posted = ""
        description = ""
        if _wants_detail(title):
            try:
                parsed = _job_posting(http_get_text(url, company_name))
            except IngestionError as exc:
                logger.warning("%s: Jobvite detail failed: %s", company_name, exc)
                parsed = {}
            title = str(parsed.get("title") or title)
            location = _location(parsed)
            posted = str(parsed.get("datePosted") or "")
            description = html_to_text(str(parsed.get("description") or ""))
        postings.append(
            JobPosting(
                title=title,
                company=company_name,
                location=location,
                posted_date=posted,
                url=url,
                description=description,
            )
        )
    return postings
```

Register `"jobvite": fetch_jobvite_jobs` in `FETCHERS` after `jazzhr`.

- [ ] **Step 4: Run the test to verify it passes**

Run: `python3 -m unittest tests.test_jobvite tests.test_jazzhr -v`

Expected: `OK`

- [ ] **Step 5: Commit**

```bash
git add ingestion/jobvite.py tests/test_jobvite.py ingestion/runner.py
git commit -m "Add a Jobvite job-board client that reads the public career pages."
```

---

### Task 3: Probe unresolved US names

**Files:**
- Modify: `scripts/discover_ats.py`
- Create: `config/builtin_us_unresolved_seed.json` only if it is missing. The Rippling probe already built this file. Reuse it.
- Create after each process exits: `config/companies.discovered.jazzhr.json`, then `config/companies.discovered.jobvite.json`

**Interfaces:**
- Consumes: a new text fetch in `scripts/discover_ats.py`. Do not use the existing `http_get`. That helper JSON-parses the body and returns `(status, None)` when the body is XML or HTML, so every JazzHR and Jobvite board would be stored as a miss.
- Produces: `try_jazzhr(token: str) -> tuple[bool, int, str | None]` and `try_jobvite(token: str) -> tuple[bool, int, str | None]`, appended to `PROBES` in that order.

- [ ] **Step 1: Add the two probes**

`try_jazzhr` requests `https://app.jazz.co/feeds/export/jobs/{token}`. Status 404 returns a miss. Status 200 with a body that contains at least one `<job>` returns a hit. The count is the number of `<job>` tags. The sample is the first `<title>` CDATA value, truncated to 80 characters. Any other status is a miss.

`try_jobvite` requests `https://jobs.jobvite.com/{token}/jobs`. A hit requires HTTP 200 and at least one `/{token}/job/{id}` match. The count is the number of unique ids. The sample is the first id. The Jobvite help page has no such link and is a miss.

Do not call these functions from `discover_one` unless `--ats jazzhr` or `--ats jobvite` is passed. `--ats` already limits `PROBES`.

- [ ] **Step 2: Run JazzHR only**

The laptop must stay awake. One process:

```bash
caffeinate -is python3 -u scripts/discover_ats.py \
  --seed config/builtin_us_unresolved_seed.json \
  --out config/companies.discovered.jazzhr.json \
  --workers 24 --ats jazzhr
```

Expected: the process prints `Probing`, then `Done:`, then `By ATS:` including `jazzhr`. Do not start Jobvite while this process is running.

- [ ] **Step 3: Run Jobvite only**

After the JazzHR process exits 0:

```bash
caffeinate -is python3 -u scripts/discover_ats.py \
  --seed config/builtin_us_unresolved_seed.json \
  --out config/companies.discovered.jobvite.json \
  --workers 24 --ats jobvite
```

Expected: `Done:` and `By ATS:` including `jobvite`.

- [ ] **Step 4: Commit the probe code and both finished JSON files**

Do not commit a partial file. Do not commit `config/companies.discovered.builtin_us.partial.json` or `PROJECT_BRIEF.md`.

```bash
git add scripts/discover_ats.py config/builtin_us_unresolved_seed.json \
  config/companies.discovered.jazzhr.json config/companies.discovered.jobvite.json
git commit -m "Probe unresolved US company names for JazzHR and Jobvite boards."
```

Stop. Do not merge into `config/companies.json`. Do not push. Report the two `Done:` lines and how many names were probed.

---

### Task 4: Merge, only after the user asks

**Files:**
- Modify: `config/companies.json`
- Append: `SESSION_LOG.md`

- [ ] **Step 1: Merge kept boards**

Use the same keep rules as the Rippling merge. From each discovered file, keep a row when `status` is `resolved`, `ats` is `jazzhr` or `jobvite`, `job_count_at_discovery` is from 1 through 999, `sample_title` does not match `(?i)\b(sample|test)\b`, and `scripts.seed_from_builtin._drop_reason(name)` is `None`. Skip a pair that is already present. Append:

```python
{
    "name": name,
    "ats": ats,
    "board_token": token,
    "status": "resolved",
    "notes": "JazzHR board from the unresolved US name probe.",
}
```

Use `Jobvite board from the unresolved US name probe.` for Jobvite rows.

- [ ] **Step 2: Commit and stop**

```bash
git add config/companies.json SESSION_LOG.md
git commit -m "Add the JazzHR and Jobvite boards that passed the unresolved-name probe."
```

Do not push. Tell the user the board counts and that GitHub `main` is unchanged. The daily run uses these boards only after the user asks for that push.
