"""Deterministic filters — no LLM.

Order matters: cheap title/location checks first, then sponsorship on body
text, then posted-date freshness, then dedupe against the seen-jobs store.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ingestion.schema import JobPosting

logger = logging.getLogger(__name__)

DEFAULT_FILTERS_PATH = Path(__file__).resolve().parent.parent / "config" / "filters.json"
DEFAULT_SEEN_PATH = Path(__file__).resolve().parent.parent / "data" / "seen_jobs.json"
DEFAULT_MAX_SURVIVORS = 100

SponsorshipFlag = str  # "exclusion_found" | "none_found"


@dataclass(frozen=True)
class FilteredJob:
    posting: JobPosting
    sponsorship_flag: SponsorshipFlag
    alias_urls: tuple[str, ...] = ()


def job_identity(company: str, title: str, location: str) -> str:
    """One seat, even when an ATS publishes it under several URLs."""
    return "|".join(_norm_identity_part(part) for part in (company, title, location))


def _norm_identity_part(value: str) -> str:
    text = re.sub(r"\s+", " ", value.casefold()).strip()
    return text.strip(" .,;:")


def _title_has(title_l: str, token: str) -> bool:
    """Include tokens: short alphanumeric ones (swe, fde) match whole words only.

    Exclude tokens keep plain substring matching, so 'lead' still drops 'Leader'.

    Plain substring matching let 'swe' match 'Roswell'. Longer tokens keep
    substring matching so 'software engineer' still matches 'software engineering'.
    """
    if len(token) <= 4 and token.isalnum():
        return re.search(rf"\b{re.escape(token)}\b", title_l) is not None
    return token in title_l


def load_filter_config(path: Path | None = None) -> dict[str, Any]:
    config_path = path or DEFAULT_FILTERS_PATH
    with config_path.open(encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("filters.json must be a JSON object")
    return data


def load_seen_urls(path: Path | None = None) -> set[str]:
    seen_path = path or DEFAULT_SEEN_PATH
    if not seen_path.exists():
        return set()
    with seen_path.open(encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, list):
        return {str(u) for u in data}
    if isinstance(data, dict) and isinstance(data.get("urls"), list):
        return {str(u) for u in data["urls"]}
    raise ValueError(f"unrecognized seen-jobs format in {seen_path}")


DEFAULT_SEEN_IDENTITY_MAX_AGE_DAYS = 30


def _identity_max_age_days() -> int:
    try:
        value = load_filter_config().get("seen_identity_max_age_days")
    except (OSError, ValueError):
        value = None
    return int(value) if value is not None else DEFAULT_SEEN_IDENTITY_MAX_AGE_DAYS


def _identity_dates(raw: Any, today: str) -> dict[str, str]:
    """Read `identities` as {identity: seen_at}. Old plain strings count as seen today."""
    dates: dict[str, str] = {}
    for item in raw or []:
        if isinstance(item, dict) and item.get("identity"):
            key, seen_at = str(item["identity"]), str(item.get("seen_at") or today)
        elif isinstance(item, str):
            key, seen_at = item, today
        else:
            continue
        if seen_at > dates.get(key, ""):
            dates[key] = seen_at
    return dates


def _identity_rows(dates: dict[str, str]) -> list[dict[str, str]]:
    return [{"identity": key, "seen_at": dates[key]} for key in sorted(dates)]


def _cutoff(now: datetime | None, max_age_days: int | None) -> tuple[str, str]:
    clock = now if now is not None else datetime.now(timezone.utc)
    days = _identity_max_age_days() if max_age_days is None else max_age_days
    today = clock.date()
    return today.isoformat(), (today - timedelta(days=days)).isoformat()


def _read_seen_file(seen_path: Path) -> dict[str, Any]:
    if not seen_path.exists():
        return {}
    with seen_path.open(encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {}


def load_seen_identities(
    path: Path | None = None,
    *,
    now: datetime | None = None,
    max_age_days: int | None = None,
) -> set[str]:
    """Seats seen in the last `max_age_days` days (default 30, from filters.json)."""
    today, cutoff = _cutoff(now, max_age_days)
    data = _read_seen_file(path or DEFAULT_SEEN_PATH)
    dates = _identity_dates(data.get("identities"), today)
    return {key for key, seen_at in dates.items() if seen_at >= cutoff}


def save_seen_urls(
    urls: set[str],
    path: Path | None = None,
    identities: set[str] | None = None,
    *,
    now: datetime | None = None,
    max_age_days: int | None = None,
) -> None:
    """Write URLs and dated identities. New identities are stamped today; expired ones drop."""
    seen_path = path or DEFAULT_SEEN_PATH
    today, cutoff = _cutoff(now, max_age_days)
    existing = _identity_dates(_read_seen_file(seen_path).get("identities"), today)
    if identities is None:
        dates = existing
    else:
        dates = {key: existing.get(key, today) for key in identities}
    dates = {key: seen_at for key, seen_at in dates.items() if seen_at >= cutoff}
    seen_path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {"urls": sorted(urls)}
    if dates:
        payload["identities"] = _identity_rows(dates)
    seen_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def merge_seen_payload(
    current: dict[str, Any],
    incoming: dict[str, Any],
    *,
    now: datetime | None = None,
    max_age_days: int | None = None,
) -> dict[str, Any]:
    """Union two seen stores so an overlapping run does not drop the other's URLs.

    For an identity on both sides, the later `seen_at` wins. Expired identities drop,
    so pruning on save is not undone by main's older copy.
    """
    today, cutoff = _cutoff(now, max_age_days)
    urls = {str(url) for url in current.get("urls") or []}
    urls.update(str(url) for url in incoming.get("urls") or [])
    dates = _identity_dates(current.get("identities"), today)
    for key, seen_at in _identity_dates(incoming.get("identities"), today).items():
        if seen_at > dates.get(key, ""):
            dates[key] = seen_at
    dates = {key: seen_at for key, seen_at in dates.items() if seen_at >= cutoff}
    payload: dict[str, Any] = {"urls": sorted(urls)}
    if dates:
        payload["identities"] = _identity_rows(dates)
    return payload


def mark_results_seen(
    results: list[Any],
    *,
    email_sent: bool,
    urls: set[str],
    identities: set[str],
) -> None:
    """Mark no after score. Mark strong/maybe, and their clone URLs, after email."""
    for result in results:
        fit = result.fit.lower()
        take = fit == "no" or (fit in {"strong", "maybe"} and email_sent)
        if not take:
            continue
        urls.add(result.url)
        urls.update(getattr(result, "alias_urls", ()))
        identities.add(job_identity(result.company, result.title, result.location))


def apply_survivor_ceiling(
    jobs: list[FilteredJob],
    *,
    max_survivors: int | None = None,
    filter_config: dict[str, Any] | None = None,
) -> tuple[list[FilteredJob], int]:
    """Keep the newest postings up to max_survivors (posted_date descending).

    Returns (kept, ceiling_drop_count).
    """
    cfg = filter_config if filter_config is not None else load_filter_config()
    if max_survivors is None:
        max_survivors = _max_survivors(cfg.get("max_survivors", DEFAULT_MAX_SURVIVORS))
    if max_survivors <= 0 or len(jobs) <= max_survivors:
        return jobs, 0

    ranked = sorted(
        jobs,
        key=lambda item: _parse_posted_date(item.posting.posted_date)
        or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    kept = ranked[:max_survivors]
    dropped = len(jobs) - len(kept)
    logger.info(
        "survivor ceiling: max=%d input=%d kept=%d ceiling_drop=%d",
        max_survivors,
        len(jobs),
        len(kept),
        dropped,
    )
    return kept, dropped


def filter_postings(
    postings: list[JobPosting],
    *,
    filter_config: dict[str, Any] | None = None,
    seen_urls: set[str] | None = None,
    seen_identities: set[str] | None = None,
    extra_skip_urls: set[str] | None = None,
    now: datetime | None = None,
) -> list[FilteredJob]:
    """Apply title → location → sponsorship → freshness → dedupe.

    Freshness sits after sponsorship and before URL-based seen dedupe so
    stale postings never consume a Claude call or a seen-store slot.
    `extra_skip_urls` is for quarantine (and similar) without mixing stores.
    """
    cfg = filter_config if filter_config is not None else load_filter_config()
    if seen_urls is None:
        seen = load_seen_urls()
        identities = (
            load_seen_identities() if seen_identities is None else set(seen_identities)
        )
    else:
        seen = set(seen_urls)
        identities = set(seen_identities or ())
    clock = now if now is not None else datetime.now(timezone.utc)

    title_include = _lower_list(cfg.get("title_include_any", []))
    title_exclude = _lower_list(cfg.get("title_exclude_any", []))
    location_include = _lower_list(cfg.get("location_include_any", []))
    remote_us = _lower_list(cfg.get("remote_us_include_any", []))
    remote_non_us = _lower_list(cfg.get("remote_non_us_exclude_any", []))
    phrases = _lower_list(cfg.get("sponsorship_exclusion_phrases", []))
    max_age_days = _max_age_days(cfg.get("max_age_days", 7))
    skip_urls = set(seen)
    if extra_skip_urls:
        skip_urls |= set(extra_skip_urls)

    kept_rows: list[tuple[JobPosting, SponsorshipFlag, str]] = []
    alias_by_identity: dict[str, list[str]] = {}
    stats = {
        "input": len(postings),
        "title_drop": 0,
        "location_drop": 0,
        "sponsorship_drop": 0,
        "freshness_drop": 0,
        "dedupe_drop": 0,
        "kept": 0,
    }

    for posting in postings:
        title_l = posting.title.lower()
        if title_include and not any(_title_has(title_l, k) for k in title_include):
            stats["title_drop"] += 1
            continue
        if title_exclude and any(k in title_l for k in title_exclude):
            stats["title_drop"] += 1
            continue

        location_l = posting.location.lower()
        if not _location_allowed(
            location_l,
            geo_include=location_include,
            remote_us_include=remote_us,
            remote_non_us_exclude=remote_non_us,
        ):
            stats["location_drop"] += 1
            continue

        flag, matched_phrase = sponsorship_flag(posting.description, phrases)
        if flag == "exclusion_found":
            stats["sponsorship_drop"] += 1
            logger.info(
                "sponsorship exclusion: %s — %s (%s)",
                posting.company,
                posting.title,
                matched_phrase,
            )
            continue

        if _is_stale(posting.posted_date, max_age_days=max_age_days, now=clock):
            stats["freshness_drop"] += 1
            continue

        identity = job_identity(posting.company, posting.title, posting.location)
        if (
            posting.url in skip_urls
            or identity in identities
            or identity in alias_by_identity
        ):
            stats["dedupe_drop"] += 1
            if identity in alias_by_identity and posting.url not in skip_urls:
                alias_by_identity[identity].append(posting.url)
            continue

        alias_by_identity[identity] = []
        kept_rows.append((posting, flag, identity))

    kept = [
        FilteredJob(
            posting=posting,
            sponsorship_flag=flag,
            alias_urls=tuple(alias_by_identity[identity]),
        )
        for posting, flag, identity in kept_rows
    ]
    stats["kept"] = len(kept)
    logger.info(
        "filter stats: input=%d title_drop=%d location_drop=%d "
        "sponsorship_drop=%d freshness_drop=%d dedupe_drop=%d kept=%d",
        stats["input"],
        stats["title_drop"],
        stats["location_drop"],
        stats["sponsorship_drop"],
        stats["freshness_drop"],
        stats["dedupe_drop"],
        stats["kept"],
    )
    return kept


def _max_survivors(value: Any) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return DEFAULT_MAX_SURVIVORS
    return n if n > 0 else DEFAULT_MAX_SURVIVORS


def sponsorship_flag(
    description: str,
    phrases: list[str],
) -> tuple[SponsorshipFlag, str | None]:
    """Red-flag only. none_found ≠ confirmed sponsorship available."""
    text = description.lower()
    for phrase in phrases:
        if _phrase_in_text(phrase, text):
            return "exclusion_found", phrase
    return "none_found", None


US_STATE_NAMES = (
    "alabama",
    "alaska",
    "arizona",
    "arkansas",
    "california",
    "colorado",
    "connecticut",
    "delaware",
    "florida",
    "georgia",
    "hawaii",
    "idaho",
    "illinois",
    "indiana",
    "iowa",
    "kansas",
    "kentucky",
    "louisiana",
    "maine",
    "maryland",
    "massachusetts",
    "michigan",
    "minnesota",
    "mississippi",
    "missouri",
    "montana",
    "nebraska",
    "nevada",
    "new hampshire",
    "new jersey",
    "new mexico",
    "new york",
    "north carolina",
    "north dakota",
    "ohio",
    "oklahoma",
    "oregon",
    "pennsylvania",
    "rhode island",
    "south carolina",
    "south dakota",
    "tennessee",
    "texas",
    "utah",
    "vermont",
    "virginia",
    "washington",
    "west virginia",
    "wisconsin",
    "wyoming",
    "district of columbia",
)
US_STATE_ABBREVS = (
    "al",
    "ak",
    "az",
    "ar",
    "ca",
    "co",
    "ct",
    "de",
    "fl",
    "ga",
    "hi",
    "id",
    "il",
    "in",
    "ia",
    "ks",
    "ky",
    "la",
    "me",
    "md",
    "ma",
    "mi",
    "mn",
    "ms",
    "mo",
    "mt",
    "ne",
    "nv",
    "nh",
    "nj",
    "nm",
    "ny",
    "nc",
    "nd",
    "oh",
    "ok",
    "or",
    "pa",
    "ri",
    "sc",
    "sd",
    "tn",
    "tx",
    "ut",
    "vt",
    "va",
    "wa",
    "wv",
    "wi",
    "wy",
    "dc",
)
_US_ABBREV_RE = re.compile(
    r"(?:^|[\s,])(?:" + "|".join(US_STATE_ABBREVS) + r")(?:$|[\s,])"
)


def _us_state_hit(location_l: str) -> bool:
    if any(name in location_l for name in US_STATE_NAMES):
        return True
    return _US_ABBREV_RE.search(location_l) is not None


def _non_us_country(location_l: str, tokens: list[str]) -> bool:
    """True when a non-US country token is present.

    `india` must not match inside `indiana`.
    """
    for token in tokens:
        if not token:
            continue
        if token == "india":
            if re.search(r"\bindia\b", location_l):
                return True
            continue
        if token in location_l:
            return True
    return False


def _location_allowed(
    location_l: str,
    *,
    geo_include: list[str],
    remote_us_include: list[str],
    remote_non_us_exclude: list[str],
) -> bool:
    """US state/city hit OR US-remote (not global remote).

    - Full state names and comma/space-bounded postal abbreviations pass.
    - A non-US country token still drops, including when a state name is also present.
    - Bare `remote` alone is not a geo include token.
    - Remote path: drop if a non-US country/region token appears; keep if a
      US signal appears; bare \"Remote\" with neither still kept (residual noise).
    """
    if _non_us_country(location_l, remote_non_us_exclude):
        return False

    if _us_state_hit(location_l) or any(token and token in location_l for token in geo_include):
        return True

    if "remote" not in location_l:
        return False

    if any(token and token in location_l for token in remote_us_include):
        return True

    # Ambiguous remote-only location strings — keep for recall; expect some noise.
    return True


def _is_stale(posted_date: str | None, *, max_age_days: int, now: datetime) -> bool:
    """True only when posted_date parses and is older than max_age_days.

    Missing / empty / unparseable dates are kept (return False).
    """
    parsed = _parse_posted_date(posted_date)
    if parsed is None:
        return False
    cutoff = now - timedelta(days=max_age_days)
    return parsed < cutoff


def _parse_posted_date(value: str | None) -> datetime | None:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    # ATS feeds use ISO-8601; accept trailing Z and naive timestamps as UTC.
    normalized = raw.replace("Z", "+00:00") if raw.endswith("Z") else raw
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _max_age_days(value: Any) -> int:
    try:
        days = int(value)
    except (TypeError, ValueError):
        return 7
    return days if days > 0 else 7


def _phrase_in_text(phrase: str, text: str) -> bool:
    # Prefer substring for multi-word phrases. For short tokens like "itar",
    # require a word boundary so we don't match random substrings.
    if " " in phrase or "." in phrase:
        return phrase in text
    return re.search(rf"\b{re.escape(phrase)}\b", text) is not None


def _lower_list(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    # Do not strip: tokens like " il " / ", il" need surrounding spaces/commas.
    return [str(v).lower() for v in values if str(v).strip()]
