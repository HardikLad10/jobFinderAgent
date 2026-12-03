"""Persistent quarantine for URLs that repeatedly fail scoring.

After QUARANTINE_AFTER failed attempts (invalid/error), the URL is set aside
so it stops burning Opus calls. Tracked separately from seen_jobs.json.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_QUARANTINE_PATH = (
    Path(__file__).resolve().parent.parent / "data" / "quarantine.json"
)
QUARANTINE_AFTER = 3


@dataclass
class QuarantineEntry:
    url: str
    attempts: int
    last_error: str
    quarantined: bool
    updated_at: str
    note: str = ""


def load_quarantine(path: Path | None = None) -> dict[str, QuarantineEntry]:
    qpath = path or DEFAULT_QUARANTINE_PATH
    if not qpath.exists():
        return {}
    data = json.loads(qpath.read_text(encoding="utf-8"))
    entries = data.get("entries", data) if isinstance(data, dict) else data
    if not isinstance(entries, list):
        raise ValueError(f"unrecognized quarantine format in {qpath}")
    out: dict[str, QuarantineEntry] = {}
    for row in entries:
        if not isinstance(row, dict) or not row.get("url"):
            continue
        url = str(row["url"])
        out[url] = QuarantineEntry(
            url=url,
            attempts=int(row.get("attempts", 0)),
            last_error=str(row.get("last_error", "")),
            quarantined=bool(row.get("quarantined", False)),
            updated_at=str(row.get("updated_at", "")),
            note=str(row.get("note", "")),
        )
    return out


def save_quarantine(
    store: dict[str, QuarantineEntry],
    path: Path | None = None,
) -> None:
    qpath = path or DEFAULT_QUARANTINE_PATH
    qpath.parent.mkdir(parents=True, exist_ok=True)
    entries = [
        {
            "url": e.url,
            "attempts": e.attempts,
            "last_error": e.last_error,
            "quarantined": e.quarantined,
            "updated_at": e.updated_at,
            "note": e.note,
        }
        for e in sorted(store.values(), key=lambda x: x.url)
    ]
    payload = {"entries": entries}
    qpath.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def quarantined_urls(store: dict[str, QuarantineEntry] | None = None) -> set[str]:
    data = store if store is not None else load_quarantine()
    return {url for url, e in data.items() if e.quarantined}


def record_failure(
    store: dict[str, QuarantineEntry],
    url: str,
    *,
    error: str,
    now: datetime | None = None,
) -> QuarantineEntry:
    """Increment attempt count; quarantine at QUARANTINE_AFTER failures."""
    clock = now or datetime.now(timezone.utc)
    stamp = clock.isoformat()
    entry = store.get(url)
    if entry is None:
        entry = QuarantineEntry(
            url=url,
            attempts=0,
            last_error="",
            quarantined=False,
            updated_at=stamp,
        )
    entry.attempts += 1
    entry.last_error = error[:500]
    entry.updated_at = stamp
    if entry.attempts >= QUARANTINE_AFTER and not entry.quarantined:
        entry.quarantined = True
        entry.note = (
            f"Quarantined after {entry.attempts} failed scoring attempts "
            f"(invalid/error). Last error: {entry.last_error}"
        )
        logger.warning("quarantined %s after %d failures", url, entry.attempts)
    store[url] = entry
    return entry


def clear_failure(store: dict[str, QuarantineEntry], url: str) -> None:
    """Successful score clears the failure streak (does not un-quarantine)."""
    entry = store.get(url)
    if entry is None or entry.quarantined:
        return
    if entry.attempts:
        entry.attempts = 0
        entry.last_error = ""
        entry.updated_at = datetime.now(timezone.utc).isoformat()
        store[url] = entry


def merge_quarantine_payload(
    current: dict[str, Any],
    incoming: dict[str, Any],
    base: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Merge this run's quarantine (`current`) with main's (`incoming`).

    With `base` (the file this run started from): a side that did not change a row
    since base yields to the side that did, so a cleared failure streak lands.
    When both changed a row, keep the higher attempt count; quarantine sticks.
    """
    if base is not None:
        return _three_way_quarantine(current, incoming, base)
    by_url: dict[str, dict[str, Any]] = {}
    rows = list(current.get("entries") or []) + list(incoming.get("entries") or [])
    for row in rows:
        if not isinstance(row, dict) or not row.get("url"):
            continue
        url = str(row["url"])
        previous = by_url.get(url)
        if previous is None:
            by_url[url] = dict(row)
            continue
        if int(row.get("attempts", 0)) >= int(previous.get("attempts", 0)):
            chosen = dict(row)
            other = previous
        else:
            chosen = dict(previous)
            other = row
        if previous.get("quarantined") or row.get("quarantined"):
            chosen["quarantined"] = True
        if not chosen.get("note") and other.get("note"):
            chosen["note"] = other.get("note")
        by_url[url] = chosen
    return {"entries": [by_url[url] for url in sorted(by_url)]}


def _rows_by_url(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(row["url"]): dict(row)
        for row in payload.get("entries") or []
        if isinstance(row, dict) and row.get("url")
    }


def _three_way_quarantine(
    current: dict[str, Any],
    incoming: dict[str, Any],
    base: dict[str, Any],
) -> dict[str, Any]:
    ours, theirs, old = _rows_by_url(current), _rows_by_url(incoming), _rows_by_url(base)
    merged: dict[str, dict[str, Any]] = {}
    for url in set(ours) | set(theirs):
        mine, other, was = ours.get(url), theirs.get(url), old.get(url)
        if other == was:
            chosen = mine
        elif mine == was:
            chosen = other
        else:
            both = {"entries": [row for row in (mine, other) if row is not None]}
            chosen = merge_quarantine_payload(both, {})["entries"][0]
        if chosen is not None:
            stuck = [row for row in (mine, other, was) if row and row.get("quarantined")]
            if stuck:
                # A quarantined URL stays quarantined, with its highest attempt count.
                chosen = dict(max(stuck, key=lambda row: int(row.get("attempts", 0))))
            merged[url] = chosen
    return {"entries": [merged[url] for url in sorted(merged)]}


def to_public_dict(store: dict[str, QuarantineEntry]) -> dict[str, Any]:
    return {
        "entries": [
            {
                "url": e.url,
                "attempts": e.attempts,
                "last_error": e.last_error,
                "quarantined": e.quarantined,
                "updated_at": e.updated_at,
                "note": e.note,
            }
            for e in sorted(store.values(), key=lambda x: x.url)
        ]
    }
