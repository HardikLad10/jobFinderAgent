# Job Finder Agent

A daily, unattended job search for full-time, new-grad software roles (SWE, Forward Deployed Engineer, AI Engineer) in the US.

Every morning it reads thousands of public company job boards. It filters the postings with plain rules, asks Claude whether each remaining job fits the resume, and emails the good matches.

## Why it exists

Job aggregators often show postings a day or more after they go live, and they mix in a lot of noise. The real work is checking dozens of company career pages by hand every day.

This agent does that checking. It reads the company job boards directly, so it sees postings when they go live. Plain rules throw out jobs that don't qualify. Claude is used for only one step: deciding whether a job fits the resume.

## How it works

```
job boards ──► ingest ──► filter (rules) ──► match (Claude) ──► email
```

1. **Ingest.** It fetches postings from the public job-board feeds of about 8,600 companies on Greenhouse, Lever, Ashby, BreezyHR, SmartRecruiters, Workable, Recruitee, Rippling, JazzHR (its XML feed, or its applytojob.com careers page when the feed is missing), and Jobvite.
2. **Filter.** These are plain rules, with no AI:
   - The title must be a SWE, FDE, or AI Engineer role.
   - The job must be in a US location or US-remote.
   - The description must not say the employer won't sponsor a visa.
   - The posting must be from the last 3 days.
   - The job must not have been judged on an earlier day.
3. **Match.** Claude scores each remaining job `strong`, `maybe`, or `no` against [`config/resume_profile.md`](config/resume_profile.md). It also says which version of the resume to send.
4. **Email.** Strong and maybe matches are sent in one email through [Resend](https://resend.com), in separate Strong and Maybe sections. Each job is a short card: company and title, location and which resume to send, one or two lines on what the job is, two or three lines on why the profile fits, and the link. If nothing matches, no email is sent.

A GitHub Actions workflow runs this every morning at 5:00 AM Central. After the run, it commits the list of jobs it has already judged back to the repo, so the same job isn't scored twice.

## Quick start

You need Python 3.10 or newer (the workflow uses 3.12). The pipeline uses only the standard library, so there is nothing to install.

```bash
cp .env.example .env        # add ANTHROPIC_API_KEY and RESEND_API_KEY
python3 run_pipeline.py --skip-match       # fetch and filter only, no Claude, no email
python3 run_pipeline.py --dry-run-email    # full run, print the email instead of sending it
python3 run_pipeline.py --send-email --mark-seen   # what the daily workflow runs
```

| Flag | Effect |
|------|--------|
| `--skip-match` | Stop after the filters. Claude is not called. |
| `--reuse-ingest` | Reuse the last fetch (`data/latest_ingestion.json`) instead of fetching again. |
| `--companies PATH` | Run against a smaller company list. |
| `--dry-run-email` | Print the email instead of sending it. |
| `--send-email` | Send the email through Resend. |
| `--mark-seen` | Record judged jobs in `data/seen_jobs.json`. |

Run the tests:

```bash
python3 -m unittest discover -s tests
```

## Configuration

| File | What it controls |
|------|------------------|
| [`config/companies.json`](config/companies.json) | Which boards are fetched (`ats`, `board_token`, `status`) |
| [`config/filters.json`](config/filters.json) | Title, location, sponsorship, and freshness rules |
| [`config/resume_profile.md`](config/resume_profile.md) | The profile Claude matches against |
| `.env` | API keys and email addresses (see [`.env.example`](.env.example)) |

## Project layout

| Path | Contents |
|------|----------|
| `ingestion/` | One client per job-board system, normalized to one posting schema |
| `filtering/` | Rule-based filters and the seen-jobs store |
| `matching/` | The Claude fit call and the quarantine for posts that keep failing |
| `delivery/` | Email formatting and sending |
| `scripts/` | Board discovery, evaluation, and maintenance scripts |
| `tests/` | Unit tests |
| `.github/workflows/` | The daily search and two reminder workflows |
| `data/seen_jobs.json`, `data/quarantine.json` | State saved between runs. Other `data/` files are local only. |

## Documentation

- [`PROJECT_BRIEF.md`](PROJECT_BRIEF.md) is the design spec. It covers the architecture, what is in and out of scope, and why.
- [`SESSION_LOG.md`](SESSION_LOG.md) is the build log. It records each change with its date, the reason for it, and any measurements.
