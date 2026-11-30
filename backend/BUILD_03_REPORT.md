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
| 14 | `b03_13` permissions, authorisation matrix, OpenAPI snapshot, report | done: `b03_13` (super_admin only), the missing self-mark route, v2 §5.5 worked example, Lua partial-batch and B3 event contract tests, B3 critical coverage in the gate, §F.1 below |

## Decisions and deviations

Every deviation from 07 is recorded by step in seven companion files. Each file stays within
the 200-line rule.

- [`BUILD_03_DECISIONS_1.md`](BUILD_03_DECISIONS_1.md): before step 1, and steps 1–4 (PAY,
  sessions, attempts, ANL).
- [`BUILD_03_DECISIONS_2.md`](BUILD_03_DECISIONS_2.md): steps 5–6 (GAM engine, the answer
  transaction, batch sync, clock cases).
- [`BUILD_03_DECISIONS_3.md`](BUILD_03_DECISIONS_3.md): step 7 and step 8 parts 1–2 (session
  completion, home, boards, friends).
- [`BUILD_03_DECISIONS_4.md`](BUILD_03_DECISIONS_4.md): step 8 part 3 and step 9 (board
  flags, GAM admin, PLAN).
- [`BUILD_03_DECISIONS_5.md`](BUILD_03_DECISIONS_5.md): steps 10–12 (PRAC personal,
  rescoring, telemetry).
- [`BUILD_03_DECISIONS_6.md`](BUILD_03_DECISIONS_6.md): step 13 (audit, replay, load).
- [`BUILD_03_DECISIONS_7.md`](BUILD_03_DECISIONS_7.md): step 14 (permissions, self-mark,
  acceptance).

## Acceptance criteria (07 §F.1)

Checked at step 14 against the local stack (Postgres 17, Redis, MinIO on Colima, one laptop).
Staging does not exist yet. Items that need it are **pending**, and no capacity is claimed
from local figures.

| # | Criterion | State | Evidence |
|---|---|---|---|
| 1 | Every B3 endpoint of 14, D contracts, API tests | met, except B6 coupons | All B3 rows of 14 are served (checked against the OpenAPI document), except `POST`/`PATCH /v1/admin/coupons`, which 14 marks "3 (coupons 6)". The self-mark route was found missing at this step and added. Every route is in `tests/modules/auth/test_authz_matrix.py` |
| 2 | v2 §5.5 scenario and the 20 clock and correction cases | met | `tests/modules/gam/test_v2_worked_example.py`; the 20 cases are mapped in decisions 7, step 14 |
| 3 | 20k replay in CI; 1M replay before merge | **20k met; 1M not run (owner's call)** | `tests/regression/test_replay_small.py` runs in the gate. `test_replay_million.py` (`REPLAY_MILLION=1`) was started on 2026-11-29 and stopped at about 184k of 960k stored answers (about 4.3 h projected locally). The owner chose to merge without it (decisions 7). It is still owed, nightly or on a CI large runner |
| 4 | Concurrency R1–R5 on real Postgres | met | `tests/concurrency/`: `test_answer_duplicate_race` (R1), `test_two_devices_same_question` (R2), `test_xp_cap_race` (R3, R4), `test_late_answer_vs_settlement` (R5) |
| 5 | Lite payload ≤ 30 KB; session start p95 | **payload met; p95 pending** | `tests/modules/prac/test_payload.py::test_ten_question_lite_payload_is_within_30kb`. Session start p95 (BD-3G client, or server-side < 200 ms) needs staging |
| 6 | Stage 1 load test (answer p95 < 150 ms) | **pending** | `tests/load/practice.js` (k6, 1,000 learners) is written; it needs staging and has not been run |
| 7 | 100k rescoring < 10 min, save p95 < 200 ms during it | met locally | `tests/regression/test_rescore_benchmark.py`: 228 s; 6,585 saves at p95 50 ms, worst 335 ms, none timed out (one laptop, 2026-11-28; decisions 6). Not a production capacity figure |
| 8 | Boards rebuilt after `FLUSHALL` equal the pre-flush state | met | `tests/modules/gam/test_boards_rebuild.py::test_rebuild_equals_the_incremental_state`; the replay compares boards too |
| 9 | Coverage ≥ 85%, ≥ 95% on the critical files | met | 97.43% overall. Every file 07 lists is now in `[tool.critical_coverage]`; the lowest is `gam/internal/boards/apply.py` at 95.5%, then `settlement.py` 97.3% and `engine/answer_rules.py` 98.0%; the rest are at 100% or above 98% |
| 10 | `scripts/check.sh` green; no file over 200 lines | met | `scripts/check.sh` exit 0: 1291 passed, 1 skipped (the 1M replay, behind `REPLAY_MILLION=1`). Ruff, mypy, import-linter, boundaries, line length and the KaTeX Node tests are green; the decisions files at the root are kept within 200 lines by hand |
| 11 | Stage-4 synthetic benchmark (R-12) | **pending** | Needs a production-sized staging database (64 partitions, about 1B answers). Nothing is claimed until it runs |

**Merged without:** the 1M replay (#3), at the owner's direction. **Still owed:** the 1M
replay; and on staging, before Build 4, #5 p95, #6, #11 and the DB time per answer, which
cannot be measured meaningfully locally.
