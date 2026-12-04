"""Digest email tests: one short card per job, grouped into Strong and Maybe."""

from __future__ import annotations

import unittest

from delivery import build_email
from matching import MatchResult

# Longer than the old 120-character cap. Literal, so a trim cannot hide.
_FULL_STACK_REASONING = (
    "The Piramal claims tool was React and REST, and RainStorm is a Python "
    "distributed system. The posting's required Python is covered. Preferred "
    "Go is missing, so this is a maybe."
)
_ABOUT = "Asana makes work-management software. This engineer builds web features."
_WHY_FIT = (
    "You shipped React and REST apps at Piramal. Your RainStorm engine shows "
    "Python backend work. Go, a preferred skill, is missing."
)


def _match(
    *,
    role: str,
    fit: str = "strong",
    reasoning: str = "Required Python is on the profile.",
    about: str = "",
    why_fit: str = "",
    company: str = "Asana",
) -> MatchResult:
    return MatchResult(
        title="Software Engineer",
        company=company,
        location="San Francisco",
        url="https://example.com/job",
        posted_date="2026-10-01",
        sponsorship_flag="unknown",
        fit=fit,
        role=role,
        reasoning=reasoning,
        about=about,
        why_fit=why_fit,
    )


class BuildEmailCardTest(unittest.TestCase):
    def test_card_has_company_title_about_why_fit_and_link(self) -> None:
        built = build_email(
            [_match(role="full_stack", about=_ABOUT, why_fit=_WHY_FIT)]
        )

        self.assertIsNotNone(built)
        subject, text, html = built
        self.assertEqual(subject, "Job matches: 1 strong, 0 maybe")
        self.assertIn("Asana | Software Engineer", text)
        self.assertIn("San Francisco · Send the Full Stack resume", text)
        self.assertIn(f"What it is: {_ABOUT}", text)
        self.assertIn(f"Why you fit: {_WHY_FIT}", text)
        self.assertIn("https://example.com/job", text)
        self.assertIn("<strong>Asana</strong>", html)
        self.assertIn('href="https://example.com/job"', html)
        self.assertIn(_WHY_FIT, html)

    def test_falls_back_to_full_reasoning_without_summary(self) -> None:
        reasoning = _FULL_STACK_REASONING
        self.assertGreater(len(reasoning), 120)

        built = build_email([_match(role="full_stack", reasoning=reasoning)])

        self.assertIsNotNone(built)
        _, text, html = built
        self.assertIn(f"Why you fit: {reasoning}", text)
        self.assertNotIn("What it is:", text)
        self.assertIn(reasoning, html)

    def test_sections_are_strong_then_maybe_with_counts(self) -> None:
        built = build_email(
            [
                _match(role="ai_fde", fit="maybe", company="Pelico"),
                _match(role="new_grad", fit="strong", company="Notion"),
                _match(role="full_stack", fit="no", company="Coinbase"),
            ]
        )
        self.assertIsNotNone(built)
        subject, text, _ = built
        self.assertEqual(subject, "Job matches: 1 strong, 1 maybe")
        self.assertIn("2 jobs today: 1 strong, 1 maybe", text)
        self.assertLess(text.index("STRONG (1)"), text.index("MAYBE (1)"))
        self.assertLess(text.index("Notion"), text.index("Pelico"))
        self.assertNotIn("Coinbase", text)

    def test_resume_names(self) -> None:
        for role, name in (
            ("new_grad", "New Grad"),
            ("full_stack", "Full Stack"),
            ("ai_fde", "AI/FDE"),
        ):
            built = build_email([_match(role=role)])
            self.assertIsNotNone(built)
            self.assertIn(f"Send the {name} resume", built[1])

    def test_no_email_without_strong_or_maybe(self) -> None:
        self.assertIsNone(build_email([_match(role="full_stack", fit="no")]))

    def test_html_escapes_text(self) -> None:
        built = build_email([_match(role="full_stack", company="A&B <Co>")])
        self.assertIsNotNone(built)
        self.assertIn("A&amp;B &lt;Co&gt;", built[2])


if __name__ == "__main__":
    unittest.main()
