# Reliable 5:00 AM Start

**Date:** 2026-12-02

## Goal

Start the daily job search, the Illinois reminder, and the Research Park reminder at 5:00 AM America/Chicago, including when the laptop is asleep.

## Why the GitHub cron is not the clock

All three workflows used `cron: "0 11 * * *"` UTC. From 2026-11-16 through 2026-11-30, GitHub created those runs 6 hours 51 minutes to 12 hours 53 minutes after 5:00 AM Chicago. On 2026-12-01 GitHub created no run for any of the three. GitHub documents that `schedule` can be delayed or dropped, especially at the top of an hour, and that a dropped schedule leaves no run and no error.

The search itself takes about three hours and must keep running on GitHub, where the API keys, the email send, and the seen-job push already live.

## Decision

An external scheduler, Runhooks, calls each workflow's existing `workflow_dispatch` at 5:00 AM America/Chicago. The GitHub `schedule` trigger is removed from all three workflows. Each workflow allows one run at a time. A second start waits. It does not cancel the run already in progress.

No new agent skill is created. This is a one-time schedule change for this repository.

## Trigger

Each Runhooks job is one HTTPS POST per day:

```
POST https://api.github.com/repos/HardikLad10/jobFinderAgent/actions/workflows/<file>.yml/dispatches
Authorization: Bearer <fine-grained token>
Accept: application/vnd.github+json
Body: {"ref":"main"}
```

The three workflow files are `daily_job_search.yml`, `illinois_csod_reminder.yml`, and `research_park_reminder.yml`.

The token is a fine-grained personal access token for `HardikLad10/jobFinderAgent` only, with Actions set to read and write. It is stored in the Runhooks request header. It is not committed.

Schedule for each job: `0 5 * * *`, timezone `America/Chicago`, at least 3 retries. Runhooks emails on a failed dispatch.

## Concurrency

| Workflow | Group |
|---|---|
| Daily job search | `daily-job-search` |
| Illinois CSOD reminder | `illinois-csod-reminder` |
| Research Park reminder | `research-park-reminder` |

`cancel-in-progress` is false for all three.

## Out of scope

- Running the pipeline on the laptop.
- Changing the search, filters, email, or seen-job rules.
- Creating the GitHub token or the Runhooks account from this repository. Those stay in the user's accounts.
- A test dispatch. A real dispatch sends email and, for the daily job, runs for about three hours.
