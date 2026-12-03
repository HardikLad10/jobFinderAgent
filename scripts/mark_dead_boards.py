#!/usr/bin/env python3
"""Mark boards that returned HTTP 404 on every given run as unresolved.

Usage:
    python3 scripts/mark_dead_boards.py LOG [LOG ...] [--apply]

Each LOG is a saved GitHub Actions job log from the daily search. A board is
dead only if its 404 line appears in every log. Without --apply this prints
the list and changes nothing. With --apply it sets status "unresolved" and
keeps ats/board_token, so a board can be restored or probed again later.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPANIES = ROOT / "config" / "companies.json"
LINE = re.compile(r"ingestion failed for (?P<name>.+?): (?P=name): HTTP 404 for (?P<url>\S+)")


def dead_in_log(text: str) -> set[tuple[str, str]]:
    """(company name, failing URL) pairs that returned 404 in one log."""
    return {(m.group("name"), m.group("url")) for m in LINE.finditer(text)}


def dead_in_all(texts: list[str]) -> set[tuple[str, str]]:
    sets = [dead_in_log(text) for text in texts]
    return set.intersection(*sets) if sets else set()


def mark(companies: list[dict], dead: set[tuple[str, str]], note: str) -> int:
    changed = 0
    for row in companies:
        if row.get("status") == "unresolved":
            continue
        token = str(row.get("board_token") or "")
        name = row.get("name")
        if any(name == d_name and token and token in d_url for d_name, d_url in dead):
            row["status"] = "unresolved"
            was = f"{note}; was {row.get('ats')}/{token}"
            row["notes"] = f"{row['notes']} {was}".strip() if row.get("notes") else was
            changed += 1
    return changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("logs", nargs="+", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--note", default="HTTP 404 on every run 2026-12-02..2026-12-03")
    args = parser.parse_args(argv)

    dead = dead_in_all([p.read_text(encoding="utf-8", errors="replace") for p in args.logs])
    names = sorted({name for name, _ in dead})
    print(f"{len(names)} boards returned 404 on every run")
    for name in names:
        print(f"  {name}")
    if not args.apply:
        return 0

    companies = json.loads(COMPANIES.read_text(encoding="utf-8"))
    changed = mark(companies, dead, args.note)
    COMPANIES.write_text(json.dumps(companies, indent=2) + "\n", encoding="utf-8")
    print(f"marked {changed} rows unresolved")
    return 0


if __name__ == "__main__":
    sys.exit(main())
