"""Email delivery via Resend API.

Why Resend (not Hotmail SMTP): one API key, reliable from GitHub Actions,
no Microsoft app-password / IP-block friction.

To: hardik.lad773@gmail.com (Resend account email). Hotmail blocked until a
domain is verified at resend.com/domains.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Sequence

logger = logging.getLogger(__name__)

RESEND_API_URL = "https://api.resend.com/emails"
DEFAULT_TO_EMAIL = "hardik.lad773@gmail.com"
DEFAULT_FROM_EMAIL = "Job Finder Agent <onboarding@resend.dev>"
DEFAULT_ILLINOIS_TO_EMAILS = (
    "hardik.lad773@gmail.com",
)
NOTIFY_FITS = frozenset({"strong", "maybe"})
RESUME_SHORT = {
    "new_grad": "New Grad",
    "full_stack": "Full Stack",
    "ai_fde": "AI/FDE",
}


def load_env_var(name: str, *, default: str | None = None) -> str:
    existing = os.environ.get(name, "").strip()
    if existing:
        return existing

    env_path = Path(__file__).resolve().parent.parent / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            if key.strip() == name:
                token = value.strip().strip('"').strip("'")
                if token:
                    return token

    if default is not None:
        return default
    raise RuntimeError(f"{name} not set. Add it to .env or export it in the shell.")


def selectable_matches(matches: Sequence[Any]) -> list[Any]:
    """Only strong + maybe go in the email (locked product choice)."""
    return [m for m in matches if getattr(m, "fit", "").lower() in NOTIFY_FITS]


FIT_LEGEND = {
    "strong": "Meets every required and preferred skill.",
    "maybe": "Meets the required skills, misses a preferred one.",
}


def build_email(matches: Sequence[Any]) -> tuple[str, str, str] | None:
    """Return (subject, text, html) or None when there is nothing worth sending.

    Header counts, then separate Strong / Maybe sections. Each job is one
    short card: company and title, location and resume to send, what the job
    is (1-2 lines), why Hardik fits (2-3 lines), and the link.
    """
    chosen = selectable_matches(matches)
    if not chosen:
        return None

    strong = [m for m in chosen if m.fit.lower() == "strong"]
    maybe = [m for m in chosen if m.fit.lower() == "maybe"]

    subject = f"Job matches: {len(strong)} strong, {len(maybe)} maybe"
    count_line = f"{len(chosen)} job{'s' if len(chosen) != 1 else ''} today: {len(strong)} strong, {len(maybe)} maybe"

    text_parts = [count_line, ""]
    html_parts = [
        f'<div style="{_HTML_WRAP}">',
        f'<p style="margin:0 0 20px;font-size:15px;color:#444;">{_escape(count_line)}</p>',
    ]

    def _append_section(fit: str, rows: list[Any]) -> None:
        if not rows:
            return
        label = f"{fit.upper()} ({len(rows)})"
        legend = FIT_LEGEND[fit]
        text_parts.extend([f"=== {label} ===", legend, ""])
        html_parts.append(
            f'<h2 style="margin:24px 0 2px;font-size:16px;letter-spacing:0.5px;'
            f'color:{_SECTION_COLORS[fit]};">{_escape(label)}</h2>'
            f'<p style="margin:0 0 12px;font-size:13px;color:#777;">{_escape(legend)}</p>'
        )
        for m in rows:
            text_parts.append(format_match_block(m))
            text_parts.append("")
            html_parts.append(_html_match_block(m))

    _append_section("strong", strong)
    _append_section("maybe", maybe)
    html_parts.append("</div>")

    return subject, "\n".join(text_parts).strip() + "\n", "\n".join(html_parts)


_HTML_WRAP = (
    "max-width:640px;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',"
    "Roboto,Helvetica,Arial,sans-serif;font-size:14px;line-height:1.5;color:#222;"
)
_SECTION_COLORS = {"strong": "#1a7f37", "maybe": "#9a6700"}


def format_match_block(match: Any) -> str:
    """One plain-text job card: company and title, meta, what, why, link."""
    lines = [
        f"{match.company} | {match.title}",
        _meta_line(match),
    ]
    about = _clean(getattr(match, "about", ""))
    if about:
        lines.append(f"What it is: {about}")
    lines.append(f"Why you fit: {_why_fit_text(match)}")
    lines.append(str(match.url))
    return "\n".join(lines)


def _meta_line(match: Any) -> str:
    parts = [_clean(getattr(match, "location", ""))]
    resume = RESUME_SHORT.get(str(getattr(match, "role", "") or "").strip(), "")
    if resume:
        parts.append(f"Send the {resume} resume")
    return " · ".join(p for p in parts if p)


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())


def _why_fit_text(match: Any) -> str:
    """The email summary when the model gave one, else the scoring reasoning."""
    return _clean(getattr(match, "why_fit", "")) or _reasoning_text(match)


def _reasoning_text(match: Any) -> str:
    return _clean(getattr(match, "reasoning", ""))


def _html_match_block(match: Any) -> str:
    about = _clean(getattr(match, "about", ""))
    url = str(match.url)
    label = "color:#666;font-weight:600;"
    rows = [
        f'<div style="border:1px solid #e3e3e3;border-radius:8px;padding:14px 16px;margin:0 0 12px;">',
        f'<div style="font-size:16px;"><strong>{_escape(str(match.company))}</strong>'
        f' <span style="color:#999;">|</span> {_escape(str(match.title))}</div>',
        f'<div style="font-size:13px;color:#777;margin:2px 0 10px;">{_escape(_meta_line(match))}</div>',
    ]
    if about:
        rows.append(
            f'<p style="margin:0 0 8px;"><span style="{label}">What it is:</span> {_escape(about)}</p>'
        )
    rows.append(
        f'<p style="margin:0 0 10px;"><span style="{label}">Why you fit:</span> '
        f"{_escape(_why_fit_text(match))}</p>"
    )
    rows.append(
        f'<a href="{_escape(url)}" style="color:#0969da;font-weight:600;text-decoration:none;">'
        f"Open the job posting &rarr;</a>"
    )
    rows.append("</div>")
    return "\n".join(rows)


def send_email(
    *,
    subject: str,
    text: str,
    html: str,
    api_key: str | None = None,
    to_email: str | Sequence[str] | None = None,
    from_email: str | None = None,
) -> dict[str, Any]:
    key = api_key or load_env_var("RESEND_API_KEY")
    if to_email is None:
        recipients = [load_env_var("TO_EMAIL", default=DEFAULT_TO_EMAIL)]
    elif isinstance(to_email, str):
        recipients = [to_email]
    else:
        recipients = [addr for addr in to_email if addr]
    if not recipients:
        raise RuntimeError("no email recipients configured")
    from_addr = from_email or load_env_var("FROM_EMAIL", default=DEFAULT_FROM_EMAIL)

    payload = {
        "from": from_addr,
        "to": recipients,
        "subject": subject,
        "text": text,
        "html": html,
    }
    request = urllib.request.Request(
        RESEND_API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "jobFinderAgent/0.1",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Resend HTTP {exc.code}: {detail[:500]}") from exc

    logger.info("email sent to %s via Resend id=%s", recipients, body.get("id"))
    return body


def illinois_recipients() -> list[str]:
    """Recipients for the separate Illinois reminder email."""
    raw = None
    try:
        raw = load_env_var("ILLINOIS_TO_EMAILS")
    except RuntimeError:
        raw = None
    if raw:
        return [part.strip() for part in raw.split(",") if part.strip()]
    return list(DEFAULT_ILLINOIS_TO_EMAILS)


def deliver_matches(
    matches: Sequence[Any],
    *,
    dry_run: bool = False,
    send: bool = False,
) -> bool:
    """Build and optionally send. Returns True if an email was produced."""
    if dry_run and send:
        raise ValueError("pass only one of dry_run or send")

    built = build_email(matches)
    if built is None:
        logger.info("no strong/maybe matches — skipping email")
        print("No strong/maybe matches — email skipped.")
        return False

    subject, text, html = built
    to_addr = load_env_var("TO_EMAIL", default=DEFAULT_TO_EMAIL)

    if dry_run:
        print("=== DRY RUN EMAIL ===")
        print(f"To: {to_addr}")
        print(f"Subject: {subject}")
        print()
        print(text)
        print("=== END DRY RUN (not sent) ===")
        return True

    if send:
        send_email(subject=subject, text=text, html=html, to_email=to_addr)
        print(f"Email sent to {to_addr}: {subject}")
        return True

    return False


def deliver_illinois_reminder(
    *,
    count: int,
    software_count: int,
    analyst_count: int,
    board_url: str,
    dry_run: bool = False,
    send: bool = False,
) -> bool:
    """If count > 0, send a minimal separate reminder (not fit-matching)."""
    if dry_run and send:
        raise ValueError("pass only one of dry_run or send")
    if count <= 0:
        logger.info("Illinois CSOD: 0 postings within 1 day — reminder skipped")
        print("Illinois CSOD: 0 jobs today — reminder skipped.")
        return False

    subject = f"Illinois careers: {count} new job(s) today"
    text = (
        f"{count} new jobs found today.\n"
        f"a software jobs: {software_count}\n"
        f"b analyst jobs: {analyst_count}\n"
        f"\nBoard: {board_url}\n"
    )
    html = (
        f"<p><strong>{count} new jobs found today.</strong></p>"
        f"<p>a software jobs: {software_count}<br>"
        f"b analyst jobs: {analyst_count}</p>"
        f'<p><a href="{board_url}">Open Illinois career board</a></p>'
    )
    recipients = illinois_recipients()

    if dry_run:
        print("=== DRY RUN ILLINOIS REMINDER ===")
        print(f"To: {', '.join(recipients)}")
        print(f"Subject: {subject}")
        print()
        print(text)
        print("=== END DRY RUN (not sent) ===")
        return True

    if send:
        send_email(subject=subject, text=text, html=html, to_email=recipients)
        print(f"Illinois reminder sent to {', '.join(recipients)}: {subject}")
        return True

    return False


def deliver_research_park_reminder(
    *,
    count: int,
    software_count: int,
    intern_count: int,
    board_url: str,
    dry_run: bool = False,
    send: bool = False,
) -> bool:
    """If count > 0, send a minimal Research Park reminder (not fit-matching)."""
    if dry_run and send:
        raise ValueError("pass only one of dry_run or send")
    if count <= 0:
        logger.info("Research Park: 0 postings within 1 day — reminder skipped")
        print("Research Park: 0 jobs today — reminder skipped.")
        return False

    subject = f"Research Park careers: {count} new job(s) today"
    text = (
        f"{count} new Research Park job(s) found today.\n"
        f"software/eng/dev titles: {software_count}\n"
        f"intern titles: {intern_count}\n"
        f"\nBoard: {board_url}\n"
    )
    html = (
        f"<p><strong>{count} new Research Park job(s) found today.</strong></p>"
        f"<p>software/eng/dev titles: {software_count}<br>"
        f"intern titles: {intern_count}</p>"
        f'<p><a href="{board_url}">Open Research Park job board</a></p>'
    )
    to_addr = load_env_var("TO_EMAIL", default=DEFAULT_TO_EMAIL)

    if dry_run:
        print("=== DRY RUN RESEARCH PARK REMINDER ===")
        print(f"To: {to_addr}")
        print(f"Subject: {subject}")
        print()
        print(text)
        print("=== END DRY RUN (not sent) ===")
        return True

    if send:
        send_email(subject=subject, text=text, html=html, to_email=to_addr)
        print(f"Research Park reminder sent to {to_addr}: {subject}")
        return True

    return False


def _escape(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
