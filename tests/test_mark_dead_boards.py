from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import mark_dead_boards as mdb  # noqa: E402

LOG_A = (
    "ERROR ingestion.runner: ingestion failed for Plaid: Plaid: HTTP 404 for "
    "https://api.lever.co/v0/postings/plaid?mode=json\n"
    "ERROR ingestion.runner: ingestion failed for Kwanso: Kwanso: HTTP 502 for "
    "https://api.lever.co/v0/postings/kwanso?mode=json\n"
    "ERROR ingestion.runner: ingestion failed for Udemy: Udemy: HTTP 404 for "
    "https://boards-api.greenhouse.io/v1/boards/udemy/jobs?content=true\n"
)
LOG_B = (
    "ERROR ingestion.runner: ingestion failed for Plaid: Plaid: HTTP 404 for "
    "https://api.lever.co/v0/postings/plaid?mode=json\n"
)


class MarkDeadBoardsTest(unittest.TestCase):
    def test_only_404s_in_every_log_count(self) -> None:
        dead = mdb.dead_in_all([LOG_A, LOG_B])
        self.assertEqual({name for name, _ in dead}, {"Plaid"})

    def test_mark_keeps_board_and_notes_it(self) -> None:
        rows = [
            {"name": "Plaid", "ats": "lever", "board_token": "plaid", "status": "resolved"},
            {"name": "Udemy", "ats": "greenhouse", "board_token": "udemy", "status": "resolved"},
        ]
        changed = mdb.mark(rows, mdb.dead_in_all([LOG_A, LOG_B]), "HTTP 404 test")
        self.assertEqual(changed, 1)
        self.assertEqual(rows[0]["status"], "unresolved")
        self.assertEqual(rows[0]["board_token"], "plaid")
        self.assertEqual(rows[0]["notes"], "HTTP 404 test; was lever/plaid")
        self.assertEqual(rows[1]["status"], "resolved")


if __name__ == "__main__":
    unittest.main()
