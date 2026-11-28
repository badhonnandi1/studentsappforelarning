# Build 3 report: learning loop and gamification core

Implements [`docs/implementation/07_build_03.md`](../docs/implementation/07_build_03.md) §C.1
steps 1–14 on branch `build/03-learning-loop`. The stop rule is §F holding and the PR open.
The AI tutor (B4) and exams (B5) are out of scope.

## Progress (07 §C.1)

| Step | Scope | State |
|---|---|---|
| 1 | PAY catalogue and entitlements (`b03_01`–`b03_02`): access check, grants, quotas, trials, routes | done |
| 2 | PRAC sessions (`b03_03`): policy, composers, start/resume/abandon, payload, routes | done |
| 3 | PRAC attempts (`b03_04`–`b03_05`): scoring, effective time, notebook, answer save without GAM | done |
| 4 | ANL (`b03_07`): `record_answer`, dashboard, readiness, weak areas, rebuild | done |
| 5 | GAM engine (`b03_08`–`b03_10`): rules, calculator, ledger, cap, levels, streaks | done |
| 6 | Wire the answer transaction, repair job, batch sync, `rebuild_totals`, 17 clock cases | done |
| 7 | Session completion and `/v1/home` | done |
| 8 | Leaderboards, friends, anti-abuse flags | done: boards, read, rollover, friends, flags review, GAM admin |
| 9 | PLAN inbox and push (`b03_11`) | done: inbox, push (FCM + fake), tokens, preferences, quiet hours, countdowns, study hour, streak reminders, template editor |
| 10 | PRAC personal (`b03_06`): bookmarks, folders, notes, error reports | done: mistakes list, folders (50, unique names), bookmarks (seen rule, snippets, keyset), notes on the session payload, error reports via CMS |
| 11 | CMS-04a practice rescoring (`b03_12`) | done: corrections (resolve + consumer, one per old/new), resumable partition-walking job, adjustments, notebook/ANL recompute both ways, +3 once, no XP taken back, one notice per user, status route |
| 12 | Telemetry: `POST /v1/events:batch` → Redis stream → S3 | done: `POST /v1/events:batch` (5 types, ≤100, props ≤2 KB flat, 64 KB body, per-event rejects), Redis stream, minute flush to Parquet with acks, reclaim and trim |
| 13 | Rebuild audit job, replay harness, load scenarios | done: weekly 1% audit (ANL + PRAC/GAM sources, details to S3, error log + event), notebook fold (fixed a rebuild +5 loss), 20k replay in the gate (passes), 1M replay behind `REPLAY_MILLION=1` (not run yet), k6 `practice.js` (needs staging, not run), rescoring benchmark 100k in 228 s with save p95 50 ms (local); rescoring runs capped at 25 learners |
| 14 | `b03_13` permissions, authorisation matrix, OpenAPI snapshot, report | — |

## Decisions and deviations

Every deviation from 07 is recorded by step in
[`BUILD_03_DECISIONS_1.md`](BUILD_03_DECISIONS_1.md).

## Acceptance criteria (07 §F.1)

Filled in at step 14.
