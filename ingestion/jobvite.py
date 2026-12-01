"""Jobvite public career pages.

List: GET https://jobs.jobvite.com/{board_token}/jobs
Detail: GET https://jobs.jobvite.com/{board_token}/job/{id}

The list is HTML. Date, location, and description come from the job page
JSON-LD, and only for software-looking titles.
"""

from __future__ import annotations

import html
import json
import logging
import re
import urllib.error
import urllib.request

from .errors import IngestionError
from .schema import JobPosting
from .smartrecruiters import SWE_TITLE_HINTS
from .textutil import html_to_text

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


_TAG_RE = re.compile(r"<[^>]+>")


def _plain(fragment: str) -> str:
    text = _TAG_RE.sub(" ", fragment)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _title_in(window: str) -> str:
    """Title may be the link text, or a sibling of a "View Job" link."""
    for cls in ("jv-featured-job-title", "jv-job-list-name"):
        match = re.search(
            rf'class="{cls}"[^>]*>(.*?)</(?:div|td|a)>',
            window,
            re.S | re.I,
        )
        if not match:
            continue
        text = _plain(match.group(1))
        if text and not text.casefold().startswith("view job"):
            return text
    match = re.search(r"<a\b[^>]*>(.*?)</a>", window, re.S | re.I)
    if not match:
        return ""
    text = _plain(match.group(1))
    if not text or text.casefold().startswith("view job"):
        return ""
    return text


def _list_jobs(page: str, board_token: str) -> list[tuple[str, str]]:
    pattern = re.compile(
        rf'href="/{re.escape(board_token)}/job/([A-Za-z0-9]+)"',
        re.I,
    )
    matches = list(pattern.finditer(page))
    seen: set[str] = set()
    jobs: list[tuple[str, str]] = []
    for index, match in enumerate(matches):
        job_id = match.group(1)
        if job_id in seen:
            continue
        seen.add(job_id)
        start = matches[index - 1].end() if index else 0
        end = matches[index + 1].start() if index + 1 < len(matches) else len(page)
        title = _title_in(page[start:end])
        jobs.append((job_id, title or job_id))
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
    page = http_get_text(LIST_URL.format(board_token=board_token), company_name)
    postings: list[JobPosting] = []
    for job_id, title in _list_jobs(page, board_token):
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
