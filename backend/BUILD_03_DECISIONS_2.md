# Build 3 decisions (part 2)

Continues [`BUILD_03_DECISIONS_1.md`](BUILD_03_DECISIONS_1.md) (steps 0–4). Companion to
[`BUILD_03_REPORT.md`](BUILD_03_REPORT.md).

## Step 5: GAM engine

- **Migration names:** 07 §B's `b03_08_rewards_ledger`, `b03_09_rewards_state`,
  `b03_10_rewards_social` (03's older table numbers these differently). Social tables only;
  their services come with the leaderboards in step 8.
- **Ledger is append-only:** `app_rw` loses UPDATE as well as DELETE and TRUNCATE on
  `reward_transactions`; a correction is a new row with `reverses_id`.
- **`streak_state.started_on` (not in 01):** the first counted day of the current run, which
  the freeze-grant key `freeze:grant:{streak_started_on}:{milestone}` needs; frozen days keep
  it, so it cannot be derived from the length. CHECK: it is null exactly when the length is 0.
- **No coins column yet:** `user_totals` coins arrive with the store (B9).
- **Rules:** v1 is seeded with `effective_from` 2000-01-01; `rules_for(effective_at)` picks the
  latest version in force; versions are cached per process for 60 s. A day keeps the cap of
  the version recorded on its `daily_activity` row.
- **The 24 h repeat rule:** "XP-earning attempt" means an answer whose
  `answer_attempted` key is in the ledger. PRAC passes the other answers to the same question
  within the window as `AnswerRewardContext.nearby` (a field not in 07's list; GAM never reads
  `practice`), and GAM checks their keys. The window is either side of this answer, so a
  late-synced earlier answer cannot earn twice. A repeat earns neither +2 nor +3 and is flagged
  `repeat_suppressed`; a mistake cleared on that answer still earns its once-per-question +5.
- **Which answers earn:** practice contexts only (`practice_learn`, `practice_test`,
  `written_self`); exam answers get exam XP in B5. Flags come back as names
  (`rapid_guess`, `repeat_suppressed`); PRAC maps them to its bits in step 6.
- **Counters follow the ledger:** XP totals, the day's `xp_from_answers` and `xp_total` move
  by the rows actually inserted, so a rerun with existing keys changes nothing. The day's
  `answers_count` relies on one call per new answer (the answer's unique key, and the repair
  job only after a rolled-back savepoint).
- **Lock order:** `user_totals` → `daily_activity` → `streak_state`.
- **Daily goal:** goal XP adds to the day's `xp_total`. A day's goal is fixed when its row is
  created (the pending goal applies to days on or after `pending_goal_from`; it is promoted on
  the next activity). Choosing the current goal cancels a pending change.
- **Streak details:**
  - A day with no run to protect (length 0) is idle: no freeze is spent and no row is written,
    and a long idle gap is settled in one step.
  - A freeze is granted only while fewer than 2 are held, because a ledger row cannot have
    amount 0.
  - Freeze rows carry no enrolment.
  - A new `streak_state` starts settled through the day before its first answer.
- **Streak as shown:** the days before today are settled in memory (without writing), and
  today adds one when counted. `at_risk` means the run is above 0 and today is not counted.
  ANL's dashboard uses `gam.get_streak` (new edge ANL → GAM).
- **06:00 job:**
  - It selects users not settled through yesterday who have a run or a counted unsettled day
    (partial index `ix_streak_state_to_settle`). It re-checks under the row lock.
  - It processes 1,000 users per job and chains the next batch with
    `dedupe_key = settle:{last_user_id}:{date}` (07's `{range}`).
- **Events:** `reward.granted` for every new ledger row (boards filter `kind = 'xp'`);
  `streak.settled` for each counted, frozen or missed day settled.
- **Routes now:** `GET /v1/rewards/summary`, `PUT /v1/rewards/daily-goal` (422
  `invalid_goal` outside the rule's options) and `GET /v1/rewards/history` (keyset by
  `recorded_at`, id; `kind` filter). Leaderboards and friends come in step 8.
- **Module edges:** GAM → NFR (outbox, jobs, schedule).
- **Tests:** GAM tests use today's Dhaka date, because outbox partitions start today. R5
  (`tests/concurrency/test_late_answer_vs_settlement.py`) holds both sides after their read.
  It fails with the streak row lock removed (a counted day with a reset run).
- **In step 6 with the wiring:** the v2 §5.5 worked example, the 20 clock cases, the
  savepoint-failure repair and the reward-key paths contract test. All need the answer
  transaction.

## Step 6: the answer transaction

- **Order inside the transaction:** insert → notebook → `anl.record_answer` → GAM savepoint →
  repeat flag → `answer.recorded`, as 07 §C.4. `SET LOCAL statement_timeout = '2s'` opens it.
  The new steps live in `prac/internal/services/answer_effects.py`, so `answer_save.py` stays
  under 200 lines.
- **Savepoint failure:** `begin_nested()` around `gam.record_answer_rewards`. On any
  exception the savepoint rolls back, the error is logged (`reward_savepoint_failed`), and
  `gam.repair_from_answer` is enqueued in the same transaction (queue `gam`, dedupe
  `repair:{user}:{answer}`). The answer returns `reward_pending: true` with no streak or goal.
- **Repair without a GAM → PRAC edge:** 07's file plan has the repair job call PRAC's
  `get_answer_context`, but PRAC already calls GAM and module edges may not cycle. PRAC
  therefore registers `reward_context.load` with `gam.register_answer_loader` in its startup
  hook (the PAY recounter pattern). The loader reads the notebook transition back (`cleared`
  when this answer's time is the entry's `cleared_at`). `get_answer_context` for AI comes in
  B4.
- **Repair runs once per failure:** a retried repair job awards nothing new, by ledger keys.
  It could still count the day's `answers_count` twice if it ran twice, so the dedupe key keeps
  one job per answer.
- **Nearby answers:** PRAC hands GAM the user's answers to the same question within 7 days
  either side. GAM applies the rule's 24 h window, so a rule change up to a week needs no PRAC
  change.
- **Repeat flag:** when GAM reports `repeat_suppressed`, PRAC sets that bit on the answer row
  in the same transaction. `rapid_guess` was already set by PRAC at insert.
- **Learn result:**
  - `xp_awarded` is what the answer earned, including a +10 goal it reached.
  - `streak` is `{length, longest, freezes_held, today_counted}` and `goal` is
    `{dhaka_date, xp, goal_xp, reached}`; 14 lists only the field names.
  - A replay reads the attempt and correct XP back by ledger keys. The cleared +5 is keyed by
    question, so a replay leaves it out.
- **`answer.recorded`:**
  - It has v2 §3.3's payload. `topic_node_ids` is the primary node, then its ancestors, with
    the root last.
  - `occurred_at` is the effective time and `recorded_at` is the receipt.
  - `marks_awarded` is a decimal string.
- **ANL session count:** `new_session` is true for the first stored answer of its session.

### Step 6 (part 2): batch sync, rebuild and the clock cases

- **`POST /v1/practice/answers:sync`:**
  - Body `{answers: [SaveAnswerRequest + session_id]}`, 1 to 50 answers; 51 is a 422.
  - Each answer goes through `answer_save.save` in its own transaction, so one rejection
    never undoes another and the per-answer quota rule holds.
  - The response is `{results: [{answer_id, status, error?, result?}]}` in request order.
    `status` is `stored`, `duplicate` or `rejected`; a rejection carries the `AppError` code
    only (for example `session_not_found`). Other exceptions fail the request, as for a
    single save.
  - The shape is 07 §D.1's.
- **Sync order (deviation):** 07's file plan says `answered_at` order. Answers are instead
  saved in effective-time order (the monotonic evidence, else the receipt), then
  `answered_at`. The wall clock is audit only (v2 §5.3), so it never decides
  the order. A late day is therefore counted before a later answer in the same batch can
  settle it lazily.
- **`gam.rebuild_totals(session, user, contexts, now, compare=False)`:**
  - PRAC supplies every answer's reward context (`reward_context.for_user`, built in memory,
    one partition). GAM folds them in `recorded_at` order through the same pure rules
    (repeat window, daily cap, goal, once-per-question clear).
  - It returns the replayed answer and goal keys, the stored ones, and `missing`/`extra`.
    Without `compare` it resets `xp_total` and `level` from the ledger, which stays the
    source of truth for XP (v2 §5.6). It never writes ledger rows; a mismatch is reported,
    not repaired.
  - Session, correction and freeze rewards are outside its replay: they are not answer
    rewards and join their own key paths in steps 7 and 11.
  - The notebook transition is read back from the entry. If a question was cleared,
    reopened and cleared again, the read-back names the last clearing answer. The +5 key is
    per question, so only the day of that award can differ from the live path.
- **Key paths contract (`tests/contract/test_reward_key_paths.py`):** two learners give the
  same 13 answers with the same answer ids. One goes through the live transaction; the
  other has GAM failing in the savepoint and is repaired by the job, run in queue order. The
  ledger keys and amounts of both, and the rebuild's, are identical (77 XP: the goal, a
  repeat past 24 h and a clear). The B5 exam consumer joins this test.
- **Clock cases (`tests/modules/gam/test_clock_cases*.py`):**
  - They run on a fixed calendar (Wed 25 to Tue 1 Dec 2026) and call `answer_save.save`
    directly. The outbox has partitions only near today, so the rig captures outbox inserts
    in memory instead of writing them.
  - 17 of the 07 §C.6.2 cases are here. Case 15 (cap, then session XP) joins step 7, the
    board half of case 2 joins step 8, and 17 and 18 (key correction) join step 11.
  - The v2 §5.5 worked example needs key correction and boards, so it lands in step 11.
- **`seed`** (streak state for tests) moved from `test_settlement.py` to the GAM conftest so
  that the clock cases share it.
