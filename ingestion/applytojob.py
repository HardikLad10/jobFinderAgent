"""JazzHR hosted career pages on applytojob.com.

List: GET https://{board_token}.applytojob.com/apply
Detail: GET https://{board_token}.applytojob.com/apply/{id}/{slug}

This is the fallback for a JazzHR company whose XML feed
(`ingestion/jazzhr.py`) is missing or empty but whose careers page is live.
The subdomain and the feed token are the same string, so a board that has a
working feed stays on `jazzhr`. An unknown subdomain answers 302 to
jazzhr.com/job-seekers, which has no job links, so it reads as zero jobs.

The list is HTML. Date, location, and description come from the job page
JSON-LD, and only for software-looking titles. The list row's location is
kept when the job page has none.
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

LIST_URL = "https://{board_token}.applytojob.com/apply"
DETAIL_URL = "https://{board_token}.applytojob.com/apply/{job_id}/{slug}"

_TAG_RE = re.compile(r"<[^>]+>")
_MARKER_RE = re.compile(
    r'<i\b[^>]*fa-map-marker[^>]*>\s*</i>\s*([^<]+)', re.I
)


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


def _plain(fragment: str) -> str:
    text = _TAG_RE.sub(" ", fragment)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _wants_detail(title: str) -> bool:
    folded = title.casefold()
    return any(hint in folded for hint in SWE_TITLE_HINTS)


def job_link_pattern(board_token: str) -> re.Pattern[str]:
    """Absolute or relative link to one job: /apply/{id}/{slug}."""
    host = rf"(?:https?://{re.escape(board_token)}\.applytojob\.com)?"
    return re.compile(
        rf'<a\b[^>]*href="{host}/apply/([A-Za-z0-9]{{6,}})/([^"/?#]*)[^"]*"[^>]*>(.*?)</a>',
        re.S | re.I,
    )


def list_jobs(page: str, board_token: str) -> list[tuple[str, str, str, str]]:
    """Return (job_id, slug, title, list_location) per unique job, in page order."""
    matches = list(job_link_pattern(board_token).finditer(page))
    seen: set[str] = set()
    jobs: list[tuple[str, str, str, str]] = []
    for index, match in enumerate(matches):
        job_id, slug, inner = match.group(1), match.group(2), match.group(3)
        if job_id in seen:
            continue
        seen.add(job_id)
        title = _plain(inner) or slug.replace("-", " ") or job_id
        end = matches[index + 1].start() if index + 1 < len(matches) else len(page)
        marker = _MARKER_RE.search(page, match.end(), end)
        location = _plain(marker.group(1)) if marker else ""
        jobs.append((job_id, slug, title, location))
    return jobs


def _job_posting(page: str) -> dict:
    for block in re.findall(
        r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', page, re.S | re.I
    ):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                return item
    return {}


def _location(posting: dict) -> str:
    place = posting.get("jobLocation")
    if isinstance(place, list):
        place = place[0] if place else {}
    if not isinstance(place, dict):
        return ""
    address = place.get("address") if isinstance(place.get("address"), dict) else {}
    country = address.get("addressCountry")
    if isinstance(country, dict):
        country = country.get("name")
    parts = [
        str(address.get("addressLocality") or "").strip(),
        str(address.get("addressRegion") or "").strip(),
        str(country or "").strip(),
    ]
    return ", ".join(part for part in parts if part)


def fetch_applytojob_jobs(company_name: str, board_token: str) -> list[JobPosting]:
    page = http_get_text(LIST_URL.format(board_token=board_token), company_name)
    postings: list[JobPosting] = []
    for job_id, slug, title, list_location in list_jobs(page, board_token):
        url = DETAIL_URL.format(board_token=board_token, job_id=job_id, slug=slug)
        location = list_location
        posted = ""
        description = ""
        if _wants_detail(title):
            try:
                parsed = _job_posting(http_get_text(url, company_name))
            except IngestionError as exc:
                logger.warning("%s: applytojob detail failed: %s", company_name, exc)
                parsed = {}
            title = str(parsed.get("title") or title)
            location = _location(parsed) or list_location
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
