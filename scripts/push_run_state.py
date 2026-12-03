#!/usr/bin/env python3
"""Push seen jobs and quarantine after a run.

Two morning runs can finish together. A plain push is rejected, the workflow
goes red, and the loser's URLs never land. This unions both copies onto current
main, then pushes.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Run as `python3 scripts/push_run_state.py`, sys.path[0] is scripts/, not the repo.
sys.path.insert(0, str(ROOT))

from filtering import merge_seen_payload  # noqa: E402
from matching.quarantine import merge_quarantine_payload  # noqa: E402

FILES = ("data/seen_jobs.json", "data/quarantine.json")
COMMIT_MESSAGE = "chore: update seen jobs and quarantine after daily run"


def main() -> int:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        print("push_run_state.py only runs inside GitHub Actions", file=sys.stderr)
        return 1
    if not _dirty(FILES):
        print("seen_jobs.json / quarantine.json unchanged")
        return 0

    # The quarantine merge is three-way: base is the copy this run started from,
    # then the copy of main it last merged with.
    base = {relative: _read_ref("HEAD", relative) for relative in FILES}
    for attempt in range(1, 4):
        if attempt > 1:
            time.sleep(5)
        fetch = subprocess.run(["git", "fetch", "origin", "main"], cwd=ROOT, check=False)
        if fetch.returncode != 0:
            print(f"fetch failed, retrying ({attempt}/3)", file=sys.stderr)
            continue
        remote = {relative: _read_ref("origin/main", relative) for relative in FILES}
        merged = {
            relative: _union(relative, _read_json(ROOT / relative), remote[relative], base[relative])
            for relative in FILES
        }
        _git("reset", "--hard", "origin/main")
        for relative, payload in merged.items():
            path = ROOT / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        base = remote
        if _dirty(FILES):
            _git("add", *FILES)
            _git("commit", "-m", COMMIT_MESSAGE)
        push = subprocess.run(
            ["git", "push", "origin", "HEAD:main"],
            cwd=ROOT,
            check=False,
        )
        if push.returncode == 0:
            return 0
        print(
            f"push failed, merging main and retrying ({attempt}/3)",
            file=sys.stderr,
        )
    return 1


def _union(relative: str, local: dict, remote: dict, base: dict) -> dict:
    if relative.endswith("seen_jobs.json"):
        return merge_seen_payload(local, remote)
    return merge_quarantine_payload(local, remote, base)


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _read_ref(ref: str, relative: str) -> dict:
    result = subprocess.run(
        ["git", "show", f"{ref}:{relative}"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0 or not result.stdout.strip():
        return {}
    data = json.loads(result.stdout)
    return data if isinstance(data, dict) else {}


def _dirty(paths: tuple[str, ...]) -> bool:
    result = subprocess.run(
        ["git", "diff", "--quiet", "HEAD", "--", *paths],
        cwd=ROOT,
        check=False,
    )
    return result.returncode != 0


def _git(*args: str) -> None:
    subprocess.run(["git", *args], cwd=ROOT, check=True)


if __name__ == "__main__":
    raise SystemExit(main())
