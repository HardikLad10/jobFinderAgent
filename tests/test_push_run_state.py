"""push_run_state.py: two overlapping morning runs must both land on main."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
COPY_DIRS = ("filtering", "matching", "ingestion", "scripts")
SEEN = "data/seen_jobs.json"
QUARANTINE = "data/quarantine.json"


def _git(cwd: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    env.pop("GIT_DIR", None)
    env.pop("GIT_WORK_TREE", None)
    out = subprocess.run(
        ["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True
    )
    return out.stdout


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


class PushRunStateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.origin = self.tmp / "origin.git"
        _git(self.tmp, "init", "-q", "--bare", "-b", "main", str(self.origin))
        seed = self.tmp / "seed"
        seed.mkdir()
        for name in COPY_DIRS:
            shutil.copytree(
                PROJECT / name,
                seed / name,
                ignore=shutil.ignore_patterns("__pycache__"),
            )
        _write(seed / SEEN, {"urls": ["base"]})
        _write(seed / QUARANTINE, {"entries": []})
        _git(seed, "init", "-q", "-b", "main")
        _git(seed, "add", ".")
        _git(seed, "commit", "-q", "-m", "seed")
        _git(seed, "remote", "add", "origin", str(self.origin))
        _git(seed, "push", "-q", "origin", "main")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _clone(self, name: str) -> Path:
        path = self.tmp / name
        _git(self.tmp, "clone", "-q", str(self.origin), str(path))
        return path

    def _run(self, clone: Path) -> subprocess.CompletedProcess:
        env = {
            **os.environ,
            "GITHUB_ACTIONS": "true",
            "GIT_AUTHOR_NAME": "bot",
            "GIT_AUTHOR_EMAIL": "bot@example.com",
            "GIT_COMMITTER_NAME": "bot",
            "GIT_COMMITTER_EMAIL": "bot@example.com",
        }
        env.pop("GIT_DIR", None)
        env.pop("GIT_WORK_TREE", None)
        env.pop("PYTHONPATH", None)
        return subprocess.run(
            [sys.executable, "scripts/push_run_state.py"],
            cwd=clone,
            env=env,
            capture_output=True,
            text=True,
        )

    def _origin_json(self, relative: str) -> dict:
        return json.loads(_git(self.tmp, "--git-dir", str(self.origin), "show", f"main:{relative}"))

    def _add_url(self, clone: Path, url: str) -> None:
        data = json.loads((clone / SEEN).read_text())
        data["urls"] = sorted(set(data["urls"]) | {url})
        _write(clone / SEEN, data)

    def test_runs_as_a_plain_script(self) -> None:
        clone = self._clone("a")
        self._add_url(clone, "u1")
        result = self._run(clone)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("u1", self._origin_json(SEEN)["urls"])

    def test_second_run_merges_onto_first(self) -> None:
        a = self._clone("a")
        b = self._clone("b")
        self._add_url(a, "a1")
        self.assertEqual(self._run(a).returncode, 0)
        self._add_url(b, "b1")
        result = self._run(b)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._origin_json(SEEN)["urls"], ["a1", "b1", "base"])
        log = _git(self.tmp, "--git-dir", str(self.origin), "log", "main", "--oneline")
        self.assertEqual(log.count("chore: update seen jobs"), 2)

    def test_quarantine_is_sticky(self) -> None:
        a = self._clone("a")
        _write(
            a / QUARANTINE,
            {"entries": [{"url": "x", "attempts": 3, "quarantined": True}]},
        )
        self.assertEqual(self._run(a).returncode, 0)
        b = self._clone("b")
        _write(
            b / QUARANTINE,
            {"entries": [{"url": "x", "attempts": 0, "quarantined": False}]},
        )
        self.assertEqual(self._run(b).returncode, 0)
        entry = self._origin_json(QUARANTINE)["entries"][0]
        self.assertTrue(entry["quarantined"])
        self.assertEqual(entry["attempts"], 3)

    def test_cleared_failure_lands_on_main(self) -> None:
        """A run that clears a failure streak must not be undone by main's older count."""
        seed = self._clone("seed2")
        _write(seed / QUARANTINE, {"entries": [{"url": "x", "attempts": 2, "quarantined": False}]})
        self.assertEqual(self._run(seed).returncode, 0)
        clone = self._clone("a")
        _write(clone / QUARANTINE, {"entries": [{"url": "x", "attempts": 0, "quarantined": False}]})
        result = self._run(clone)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._origin_json(QUARANTINE)["entries"][0]["attempts"], 0)

    def test_unreachable_origin_fails_cleanly(self) -> None:
        clone = self._clone("a")
        self._add_url(clone, "u1")
        _git(clone, "remote", "set-url", "origin", str(self.tmp / "missing.git"))
        result = self._run(clone)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn("u1", json.loads((clone / SEEN).read_text())["urls"])

    def test_no_change_makes_no_commit(self) -> None:
        clone = self._clone("a")
        before = _git(self.tmp, "--git-dir", str(self.origin), "rev-parse", "main")
        result = self._run(clone)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("unchanged", result.stdout)
        after = _git(self.tmp, "--git-dir", str(self.origin), "rev-parse", "main")
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
