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

from .errors import IngestionError
from .schema import JobPosting
from .smartrecruiters import SWE_TITLE_HINTS
from .textutil import html_to_text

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
