# Reliable 5:00 AM Start Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the daily search and both reminders start at 5:00 AM Chicago time from Runhooks, and stop GitHub's cron from starting a second copy.

**Architecture:** Each workflow keeps `workflow_dispatch` and drops `schedule`. Runhooks POSTs to the GitHub dispatch API once a day per workflow. A concurrency group lets one run finish before another starts.

**Tech Stack:** GitHub Actions YAML, GitHub REST dispatch API, Runhooks cron with timezone `America/Chicago`.

**Spec:** `docs/superpowers/specs/2026-12-02-reliable-morning-start-design.md`

## Global Constraints

- Start time is 5:00 AM America/Chicago, cron `0 5 * * *`.
- The search, filters, email, and seen-job rules stay as they are.
- The fine-grained token can start Actions on `HardikLad10/jobFinderAgent` only. It is not committed.
- Do not dispatch a real workflow as a test. A dispatch sends email.
- Do not create a new agent skill.

---

## File structure

- Modify `.github/workflows/daily_job_search.yml` — remove the cron, add concurrency group `daily-job-search`.
- Modify `.github/workflows/illinois_csod_reminder.yml` — remove the cron, add concurrency group `illinois-csod-reminder`.
- Modify `.github/workflows/research_park_reminder.yml` — remove the cron, add concurrency group `research-park-reminder`.
- No application code changes.

---

### Task 1: Remove the GitHub cron and allow one run at a time

**Files:**
- Modify: `.github/workflows/daily_job_search.yml`
- Modify: `.github/workflows/illinois_csod_reminder.yml`
- Modify: `.github/workflows/research_park_reminder.yml`

**Interfaces:**
- Consumes: the existing `workflow_dispatch` trigger on each file.
- Produces: three workflows that start only from `workflow_dispatch`, each with its own concurrency group and `cancel-in-progress: false`.

- [ ] **Step 1: Replace the header of the daily workflow**

Replace the comment and `on` block, and add concurrency before `permissions`:

```yaml
# Daily unattended job search: ingest → filter → match → email.
#
# Started at 5:00 AM America/Chicago by Runhooks calling workflow_dispatch.
# GitHub's schedule event was dropped or 7–13 hours late, so this file has no cron.
name: Daily job search

on:
  workflow_dispatch:

concurrency:
  group: daily-job-search
  cancel-in-progress: false
```

- [ ] **Step 2: Replace the header of the Illinois workflow**

```yaml
# Illinois CSOD within-1-day reminder — separate from main fit-matching.
#
# Started at 5:00 AM America/Chicago by Runhooks calling workflow_dispatch.
# GitHub's schedule event was dropped or 7–13 hours late, so this file has no cron.
name: Illinois CSOD reminder

on:
  workflow_dispatch:

concurrency:
  group: illinois-csod-reminder
  cancel-in-progress: false
```

- [ ] **Step 3: Replace the header of the Research Park workflow**

```yaml
# Research Park careers within-1-day reminder — personal tracking only.
#
# Started at 5:00 AM America/Chicago by Runhooks calling workflow_dispatch.
# GitHub's schedule event was dropped or 7–13 hours late, so this file has no cron.
name: Research Park reminder

on:
  workflow_dispatch:

concurrency:
  group: research-park-reminder
  cancel-in-progress: false
```

- [ ] **Step 4: Check the three files**

Run:

```bash
python3 - << 'PY'
from pathlib import Path
files = {
    ".github/workflows/daily_job_search.yml": "daily-job-search",
    ".github/workflows/illinois_csod_reminder.yml": "illinois-csod-reminder",
    ".github/workflows/research_park_reminder.yml": "research-park-reminder",
}
for path, group in files.items():
    text = Path(path).read_text()
    assert "schedule:" not in text, path
    assert "workflow_dispatch:" in text, path
    assert f"group: {group}" in text, path
    assert "cancel-in-progress: false" in text, path
print("ok")
PY
```

Expected: `ok`

- [ ] **Step 5: Commit**

```bash
git add .github/workflows/daily_job_search.yml \
  .github/workflows/illinois_csod_reminder.yml \
  .github/workflows/research_park_reminder.yml \
  docs/superpowers/specs/2026-12-02-reliable-morning-start-design.md \
  docs/superpowers/plans/2026-12-02-reliable-morning-start.md
git commit -m "Start the morning jobs from an external scheduler instead of GitHub cron."
```

Do not push until asked. After the push, GitHub stops creating the 11:00 UTC runs. Until the Runhooks jobs exist, nothing starts these workflows except a manual run.

---

### Task 2: Create the three Runhooks jobs

This task is done in the Runhooks and GitHub account screens. It is not a repository change.

**Interfaces:**
- Consumes: `workflow_dispatch` on the three files from Task 1, on `main`.
- Produces: three Runhooks jobs that POST once a day.

- [ ] **Step 1: Create the token**

In GitHub, create a fine-grained personal access token for repository `HardikLad10/jobFinderAgent` only. Permission: Actions, read and write. No other permissions. Set an expiration and store the value in a password manager. Do not put it in this repo.

- [ ] **Step 2: Create three Runhooks jobs**

Account: Runhooks free tier. Each job uses timezone `America/Chicago`, schedule `0 5 * * *`, method POST, retries 3, and header `Accept: application/vnd.github+json`. The authorization header is `Bearer` plus the token from Step 1. Turn on the failure email.

Daily search:

```text
name: daily-job-search
url: https://api.github.com/repos/HardikLad10/jobFinderAgent/actions/workflows/daily_job_search.yml/dispatches
body: {"ref":"main"}
```

Illinois:

```text
name: illinois-csod-reminder
url: https://api.github.com/repos/HardikLad10/jobFinderAgent/actions/workflows/illinois_csod_reminder.yml/dispatches
body: {"ref":"main"}
```

Research Park:

```text
name: research-park-reminder
url: https://api.github.com/repos/HardikLad10/jobFinderAgent/actions/workflows/research_park_reminder.yml/dispatches
body: {"ref":"main"}
```

- [ ] **Step 3: Confirm a dispatch without waiting for 5:00 AM**

Do this only when a real email is acceptable. From a checkout of `main` after Task 1 is pushed:

```bash
gh workflow run research_park_reminder.yml --ref main
```

Expected: `gh run list --workflow research_park_reminder.yml --limit 1` shows a run whose event is `workflow_dispatch`, created within a minute. Do not use the daily workflow for this check. It runs for about three hours and sends the job-search email.
