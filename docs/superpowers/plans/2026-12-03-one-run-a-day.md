# One Run a Day Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop the double daily run and its duplicate email. Make sure a run's seen-jobs update always lands on main. Stop polling boards that are dead.

**Architecture:** Runhooks stays the only clock. The GitHub cron is removed, and a concurrency group lets one run finish before the next one starts. The commit-back step merges the run's seen and quarantine stores onto current main before it pushes, and retries if the push is rejected. Two filter fixes stop junk from reaching Opus: one seat posted under several URLs is scored once, and short title tokens match whole words only. Boards that return 404 on every run are marked unresolved, not deleted.

**Tech Stack:** Python 3.12, unittest, GitHub Actions YAML, git.

**Spec:** `docs/superpowers/specs/2026-12-02-reliable-morning-start-design.md` (5 AM start), plus the evidence below from the GitHub Actions logs (2026-12-03 review).

**Workspace:** `.worktrees/scoring-hub-companies` (branch `scoring-hub-companies`). Running git there inside the Cowork VM needs `GIT_DIR=../../.git/worktrees/scoring-hub-companies GIT_WORK_TREE=.`. On the Mac, plain git works.

## Evidence (GitHub Actions)

| Date (UTC) | Run | Result |
|---|---|---|
| 11-18 | cron 19:13 | Email sent. Push rejected (`fetch first`). Fixed by hand in `e951b06`. |
| 12-02 | cron 08:25 → 11:32 | Email: 7 strong, 2 maybe. Pushed. |
| 12-02 | Runhooks 11:00 → 14:13 | Email: 15 strong, 6 maybe. **Push rejected.** |
| 12-03 | Runhooks 11:00 → 14:09 | Email: 11 strong, 5 maybe. Pushed. |
| 12-03 | cron 13:03 → 16:21 | Email: 11 strong, 4 maybe (a near-duplicate of the Runhooks email). **Push rejected.** |

- The two reminder workflows also ran twice on Dec 2 and Dec 3 (cron and Runhooks).
- 12 Provectus "AI Engineer / AI Forward Deployed Engineer (Claude, AWS)" Lever posts, all at "New York", appeared in the Dec 2 Runhooks email and both Dec 3 emails. Each one is a separate URL for the same seat.
- 217 boards returned HTTP 404 on all three of the last runs (for example Plaid, Carbon Health on Lever; HubSpot, Marqeta, Amplitude, Udemy, Kayak, Iterable on Greenhouse).
- `Vireo Health — Budtender Part Time (R. Greenleaf) - Roswell, NM` reached Opus because `"swe"` in `title_include_any` matches inside "Ro**swe**ll".
- **Recovery needed: none of any size.** All 97 URLs scored in the rejected Dec 2 run are already on main, because the Dec 3 runs scored them again. From the rejected Dec 3 run, only the Vireo budtender URL is missing, and Task 3 stops that job from reaching Opus at all.

## Work already in the tree (uncommitted, edited 2026-12-03 20:01–20:03 UTC)

Someone was already partway through Tasks 1, 2, and 3 when this plan was written. The plan reviews and finishes that work. It does not rewrite it.

- All three workflows: cron removed, concurrency groups added. The daily workflow's persist step calls `python3 scripts/push_run_state.py`.
- `scripts/push_run_state.py`: fetches main, unions both stores, resets to `origin/main`, commits, pushes, and tries up to 3 times.
- `filtering/__init__.py`: `job_identity()`, `load_seen_identities()`, `merge_seen_payload()`, `mark_results_seen()`, the `alias_urls` dedupe, and an `identities` list in `seen_jobs.json`.
- `matching/quarantine.py`: `merge_quarantine_payload()`.
- `matching/__init__.py`, `run_pipeline.py`: carry `alias_urls` through and mark them seen.
- `tests/test_filters.py`: Provectus clone tests, identity tests, and a merge test.
- `data/seen_jobs.json` and `data/quarantine.json` are **stale local copies** from a laptop run on Dec 1. They must not be committed (Task 5).

## Global Constraints

- Start time is 5:00 AM America/Chicago, from Runhooks only. No `schedule:` trigger in any workflow.
- Concurrency groups: `daily-job-search`, `illinois-csod-reminder`, `research-park-reminder`, each with `cancel-in-progress: false`.
- Seen rules are unchanged: `no` is marked after scoring, `strong`/`maybe` only after a successful send, and `invalid`/`error` never.
- A merge never removes a URL from `seen_jobs.json`. A quarantined URL stays quarantined.
- The commit message for run state stays `chore: update seen jobs and quarantine after daily run`.
- Do not dispatch a real workflow as a test. A dispatch sends email.
- Push to main once, only after Hardik approves, and only while no run is in progress. Before the push, say what lands on main.

## Review Focus

1. **Both runs finish within seconds of each other:** the second push is rejected, then merges and succeeds on retry. → Task 2's `test_second_run_merges_onto_first`.
2. **The script runs as `python3 scripts/push_run_state.py`:** `sys.path[0]` is then `scripts/`, so `from filtering import …` fails before anything is pushed. → Task 2's `test_runs_as_a_plain_script`.
3. **Nothing changed in a run (a quiet day):** the script exits 0 without making a commit. → Task 2's `test_no_change_makes_no_commit`.
4. **A real new-grad role whose title matches an old seen identity** (for example "Software Engineer | Acme | Chicago" posted again months later): the persisted identity drops it forever. → Decision D1 and Task 4's test.
5. **Short tokens such as `swe`, `sde`, `ai`, `ml`:** they must match "SWE Intern" and "AI Engineer" but not "Roswell" or "Maintenance". → Task 3's tests.

## Decisions for Hardik before execution

- **D1. How long a seen identity lasts.** The in-tree code drops a new URL forever if the same company, title, and location were seen before. That fixes reposts. It also hides a real role that reopens later under the same generic title.
  **Recommendation:** collapse clones within a run (already done), and keep persisted identities for **30 days**, stored as `{"identity": ..., "seen_at": "YYYY-MM-DD"}`.
  **Alternative:** keep them forever, as written now.
- **D2. Dead boards.** **Recommendation:** set `status: "unresolved"` and keep `ats` and `board_token` with a note, so the change can be undone and the boards can be probed again later (some, such as Plaid, have probably moved to another ATS).
  **Alternative:** delete the rows.

---

### Task 1: One start per morning

**Files:**
- Modify (already edited, verify only): `.github/workflows/daily_job_search.yml`, `.github/workflows/illinois_csod_reminder.yml`, `.github/workflows/research_park_reminder.yml`

- [ ] **Step 1: Verify that no workflow has a schedule and each has its group**

Run: `grep -n "schedule\|cron\|group:\|cancel-in-progress" .github/workflows/*.yml`
Expected: no `schedule`/`cron` lines; three `group:` lines matching the Global Constraints; three `cancel-in-progress: false`.

- [ ] **Step 2: Validate the YAML**

Run: `python3 -c "import yaml,glob;[yaml.safe_load(open(f)) for f in glob.glob('.github/workflows/*.yml')];print('ok')"`
Expected: `ok`

- [ ] **Step 3: Commit**

```bash
git add .github/workflows/
git commit -m "Start each workflow only from Runhooks and run one copy at a time."
```

### Task 2: Run state always lands on main

**Files:**
- Modify: `scripts/push_run_state.py`
- Create: `tests/test_push_run_state.py`

**Interfaces:**
- Consumes: `filtering.merge_seen_payload(current: dict, incoming: dict) -> dict`, `matching.quarantine.merge_quarantine_payload(current: dict, incoming: dict) -> dict` (both already in the tree).
- Produces: `scripts/push_run_state.py` exit codes: 0 = pushed or nothing to push, 1 = three rejected pushes or not running in Actions.

- [ ] **Step 1: Write the failing tests**

Each test builds a temporary bare repo as `origin`, plus one or two clones that contain a copy of the project's `filtering/`, `matching/`, and `scripts/` directories and the two data files. Run the script with `subprocess.run([sys.executable, "scripts/push_run_state.py"], cwd=clone, env={**os.environ, "GITHUB_ACTIONS": "true"})`.

- `test_runs_as_a_plain_script`: one clone adds URL `u1` to `data/seen_jobs.json`. Exit code 0, and `git show origin/main:data/seen_jobs.json` contains `u1`.
- `test_second_run_merges_onto_first`: clones A and B both start from the same commit. A adds `a1` and pushes through the script. B adds `b1` and runs the script. Exit code 0, origin's `urls` equals `["a1", "b1", ...base]`, and `git log origin/main --oneline` shows two chore commits.
- `test_quarantine_is_sticky`: origin has `x` with `quarantined: true, attempts: 3`, and the local copy has `x` with `attempts: 0`. After the script, origin's entry for `x` has `quarantined: true` and `attempts: 3`.
- `test_no_change_makes_no_commit`: the clone is unchanged. Exit code 0, stdout contains `unchanged`, and origin's head is unchanged.

- [ ] **Step 2: Run them to verify they fail**

Run: `python3 -m unittest tests.test_push_run_state -v`
Expected: `test_runs_as_a_plain_script` and `test_second_run_merges_onto_first` FAIL with `ModuleNotFoundError: No module named 'filtering'`.

- [ ] **Step 3: Fix the import path in `scripts/push_run_state.py`**

Insert `sys.path.insert(0, str(ROOT))` before the `filtering` and `matching` imports. `ROOT` must be defined above those imports. No other behavior changes.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python3 -m unittest tests.test_push_run_state -v`
Expected: 4 tests, all PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/push_run_state.py tests/test_push_run_state.py
git commit -m "Merge seen jobs onto current main before pushing, and retry a rejected push."
```

### Task 3: Short title tokens match whole words

**Files:**
- Modify: `filtering/__init__.py` (the title include/exclude checks near lines 209–212)
- Test: `tests/test_filters.py`

**Interfaces:**
- Produces: `_title_has(title_l: str, token: str) -> bool`. For a token of 4 or fewer letters and digits only, it matches with `\b<token>\b`. Every other token keeps the current substring match, so "software engineer" still matches "software engineering intern".

- [ ] **Step 1: Write the failing tests** in `FilterHistoricalBugsTest`

- `test_swe_does_not_match_inside_a_word`: the title `Budtender Part Time (R. Greenleaf) - Roswell, NM`, with an otherwise passing location, is dropped at title (`title_drop` +1).
- `test_swe_still_matches_as_a_word`: `SWE Intern` and `Software Engineer (SWE II)` are both kept.

- [ ] **Step 2: Run them to verify the first one fails**

Run: `python3 -m unittest tests.test_filters -k swe -v`
Expected: `test_swe_does_not_match_inside_a_word` FAILS.

- [ ] **Step 3: Implement `_title_has` and use it for both include and exclude**

- [ ] **Step 4: Run the whole filter file**

Run: `python3 -m unittest tests.test_filters -v`
Expected: all PASS, including the four historical-bug tests.

- [ ] **Step 5: Commit**

```bash
git add filtering/__init__.py tests/test_filters.py
git commit -m "Match short title words like SWE as whole words, so Roswell is not a SWE job."
```

### Task 4: One seat posted under several URLs is scored once

**Files:**
- Modify (already edited): `filtering/__init__.py`, `matching/__init__.py`, `run_pipeline.py`
- Test: `tests/test_filters.py` (Provectus tests already present)

**Interfaces:**
- Consumes: the in-tree `job_identity(company, title, location) -> str`, `mark_results_seen(results, *, email_sent, urls, identities) -> None`, `FilteredJob.alias_urls`, `MatchResult.alias_urls`.
- Produces, if D1 = 30 days: `seen_jobs.json` `identities` becomes a list of `{"identity": str, "seen_at": "YYYY-MM-DD"}`. `load_seen_identities(path=None, *, now=None, max_age_days=30) -> set[str]` returns only entries from the last 30 days, and reads old plain-string entries as seen today. `merge_seen_payload` keeps the later `seen_at` for each identity.

- [ ] **Step 1: Run the existing Provectus tests**

Run: `python3 -m unittest tests.test_filters -k "provectus or several_urls or seen_role or clone or merge" -v`
Expected: PASS.

- [ ] **Step 2 (only if D1 = 30 days): Write the failing tests**

- `test_identity_older_than_30_days_is_forgotten`: an identity with `seen_at` 31 days before `now` does not drop a new URL for that seat.
- `test_identity_within_30_days_drops_new_url`: one with `seen_at` 29 days before `now` does drop it.
- `test_merge_keeps_later_seen_at`.

- [ ] **Step 3: Implement the `seen_at` storage and the age cutoff**

Use `max_age_days` from `config/filters.json` key `seen_identity_max_age_days`, with a default of 30.

- [ ] **Step 4: Run all tests**

Run: `python3 -m unittest discover -s tests -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add filtering/__init__.py matching/__init__.py run_pipeline.py tests/test_filters.py config/filters.json
git commit -m "Score one seat once when an ATS posts it under several URLs."
```

### Task 5: Dead boards, stale local state, and the log

**Files:**
- Create: `scripts/mark_dead_boards.py`
- Modify: `config/companies.json`, `SESSION_LOG.md`, `README.md`
- Restore: `data/seen_jobs.json`, `data/quarantine.json`

**Interfaces:**
- Produces: `python3 scripts/mark_dead_boards.py LOG [LOG ...] [--apply]`. It reads saved Actions job logs and finds every `ingestion failed for <name>: ... HTTP 404` that appears in **all** of the given logs. It prints the count and the names. With `--apply`, it sets `status: "unresolved"` on those rows and appends to `notes`: `HTTP 404 on every run 2026-12-02..2026-12-03; was <ats>/<board_token>`. It keeps `ats` and `board_token`. Without `--apply`, it changes nothing.

- [ ] **Step 1: Download the three logs**

Run: `gh api repos/HardikLad10/jobFinderAgent/actions/jobs/<id>/logs > /tmp/<id>.log` for runs `46841153937`, `47091600633`, and `47111833316` (get the job ids from `.../actions/runs/<run>/jobs`).

- [ ] **Step 2: Dry run**

Run: `python3 scripts/mark_dead_boards.py /tmp/*.log`
Expected: `217 boards returned 404 on every run`, followed by the names.

- [ ] **Step 3: Apply and check**

Run: `python3 scripts/mark_dead_boards.py /tmp/*.log --apply && python3 -c "import json,collections;print(collections.Counter(r['status'] for r in json.load(open('config/companies.json'))))"`
Expected: `resolved` drops from 8850 to 8633, and `unresolved` rises from 637 to 854.

- [ ] **Step 4: Restore the run-state files to main's copy**

Run: `git fetch origin main && git checkout origin/main -- data/seen_jobs.json data/quarantine.json && git status -s data/`
Expected: no output for `data/`.

- [ ] **Step 5: Bring the branch up to main**

Run: `git rebase origin/main`
Expected: replays this plan's commits onto the 2 chore commits, with no conflicts.

- [ ] **Step 6: Update the docs**

- Add a `## [2026-12-03] — One run a day` entry to `SESSION_LOG.md`. Use the evidence table above, the D1 and D2 answers, and the 217 count.
- Change the README's "Midwest / US-remote" wording to match the current rule, which keeps any US state plus US-remote.

- [ ] **Step 7: Run the full test suite**

Run: `python3 -m unittest discover -s tests -v`
Expected: all PASS.

- [ ] **Step 8: Commit**

```bash
git add scripts/mark_dead_boards.py config/companies.json SESSION_LOG.md README.md docs/superpowers/
git commit -m "Stop polling boards that return 404 every morning, and log the one-run fix."
```

### Task 6: One push to main (needs Hardik's go-ahead)

- [ ] **Step 1: Confirm that no run is in progress**

Run: `gh api 'repos/HardikLad10/jobFinderAgent/actions/runs?status=in_progress' --jq .total_count`
Expected: `0`. A run in progress still uses the old plain-push step, so pushing during one would get its state rejected.

- [ ] **Step 2: Tell Hardik what lands on main** (Tasks 1–5), and that tomorrow's 5:00 AM Runhooks run uses it.

- [ ] **Step 3: Push**

Run: `git push origin scoring-hub-companies:main`
Expected: a fast-forward.

- [ ] **Step 4: The next morning, check for one run and one email**

Run: `gh api 'repos/HardikLad10/jobFinderAgent/actions/runs?created=>=<date>' --jq '.workflow_runs[]|[.name,.event,.conclusion]|@tsv'`
Expected: one `workflow_dispatch` run each for Daily job search, Illinois CSOD reminder, and Research Park reminder, with no `schedule` runs, and the daily run's persist step green.

## Not in this plan

- Probing the 217 dead names again for an ATS they may have moved to (`scripts/discover_ats.py`). That's a separate pass.
- Fetching boards in parallel. Runs take about 3 hours 10 minutes against the 6-hour limit.
- Workday.
