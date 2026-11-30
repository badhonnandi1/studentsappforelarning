# Build 3 decisions (part 6)

Step 13. Continues [`BUILD_03_DECISIONS_5.md`](BUILD_03_DECISIONS_5.md). Companion to
[`BUILD_03_REPORT.md`](BUILD_03_REPORT.md).

### Step 13: Rebuild audit, replay harness, load scenarios

- **Audit job (`anl.audit.sample`, queue `maintenance`):** runs weekly, Friday 04:00 Dhaka,
  through a new `nfr.weekly_dhaka(weekday, time, prefix)` slot. The slot key is
  `{prefix}:{start date}` for the 7-day window, so a missed tick runs once on the next
  tick in the same week.
  - **Sample (07 says "1%", not how):** the distinct (user, enrolment) pairs in
    `daily_study` whose `hashtext(user_id) & 0x7FFFFFFF` falls in this week's bucket of 100.
    The bucket is `(iso year × 53 + iso week) % 100`. A rerun in the same week audits the
    same pairs, and every pair comes round once in 100 weeks.
    - The sample is capped at `MAX_SAMPLE` (5,000) pairs a run, so one run stays bounded.
    - The payload accepts `bucket` and `buckets` so an operator can rerun a wider or
      different slice.
  - **Ownership (R-03 holds):** ANL compares its own `topic_progress` and `daily_study`
    (`rebuild_user(compare=True)`, from B3 step 7).
    - ANL never reads `practice`. PRAC registers the pair's facts and a check of the
      notebook and the GAM projections at `prac.startup()`, via
      `anl.register_audit_source`.
    - GAM adds `audit_user`, which checks:
      - ledger keys and amounts against a replay of the reward contexts;
      - `user_totals` (XP and level) against the ledger sum;
      - each `daily_activity` row (answers, capped, XP, whether the goal key is present);
      - the streak state, against the lazy settle fold run in recorded order.
    - New module edge: `anl → nfr` (the periodic job and `publish`).
  - **Recording:** one `rebuild_audits` row per run. When there are mismatches:
    - the per-pair differences (up to 100 per pair) are stored as JSON in the events bucket
      at `audits/rebuild/{dhaka date}/{audit id}.json`, which is `details_key`;
    - `rebuild_mismatch` is logged at error level, which is the alert (the log pipeline
      pages on error-level events);
    - `anl.rebuild_mismatch` is published, with ids and counts only.
  - The audit writes nothing to the projections; repair is left to the existing rebuild
    jobs.
- **Notebook fold (`prac/internal/services/notebook_fold.py`):** the GAM rebuild used to
  infer each answer's notebook transition from the entry's current state. A question that
  was cleared and later reopened therefore lost its +5 `mistake_cleared` in the rebuilt
  ledger, and its day's `capped` flag differed.
  - Only the rebuild was affected. The live ledger and live state were right.
  - The first replay trial found it, as `extra:xp:mistake_cleared:*` from the audit.
  - The fix: the notebook is now folded in memory from the user's answers in receipt
    order. It uses the same rule as `recompute_entry`, which now shares `expected()` and
    `transition_of()` with the fold.
  - The fold gives the transition each answer's transaction saw, plus the notebook rebuilt
    from scratch, which the audit compares with `mistake_entries`.
  - **Limitation:** scores are the current ones, so after a key correction a replayed
    transition can differ from the one recorded at save time. XP is never taken back
    (§C.11). A pair with a correction can therefore report a ledger difference that is not
    drift. The details name the key, so the operator can tell.
- **Replay harness (`tests/regression/`):**
  - `replay_gen` is the pure stream: Friday 20:00 Dhaka onwards, so the stream crosses
    midnight and the Saturday boundary. It includes:
    - 5% retries with the same answer id;
    - offline sessions (one in five) whose answers arrive together up to 5 h 50 min later
      with monotonic clock evidence;
    - 3% rapid answers;
    - a 30 h gap for 30% of learners (streak breaks and freezes).
  - `replay_rig` plays the stream, drains `reward.granted` through the board consumer and
    verifies:
    - the audit comparison finds nothing for every pair;
    - `count(distinct (user, idempotency_key)) = count(*)`;
    - there is one stored answer per answer id;
    - every retry came back `duplicate`;
    - the boards rebuilt after `FLUSHDB` equal the live ones.
  - **Committed database, concurrent learners (deviation from "play the stream" as one
    sequence):** the replay creates its own database from the migrated template and plays
    learners concurrently, one connection each (`REPLAY_CONCURRENCY`, default 10).
    - Each learner's events run in that learner's own server order at their own frozen
      `now`.
    - Learners share no per-user rows, so the interleaving between learners does not change
      any projection. Boards are compared as sets after the drain.
    - Played as one sequence in the rolled-back test transaction, the run cost about 130 ms
      per answer, which was mostly savepoint round trips. 20,000 answers would have taken
      about 45 minutes.
    - The 20,000-answer run now takes about 3 minutes locally.
  - **Quotas are patched out** (`pay.consume_quota` and `refund_quota`): 1,000 answers per
    learner is far past the free limits, and quotas are not what the replay checks.
  - **Partitions:** the outbox and `processed_events` keep 7 days of day partitions ahead.
    The stream runs up to about 12 days, so the replay creates 16 days ahead first.
  - **Consumers in the replay:** only the board consumer (`reward.granted`). The ANL and
    notebook projections are written in the answer transaction, so no other consumer feeds
    a compared projection.
  - `test_replay_small.py` (20 learners × 1,000 answers, marks `slow` and `concurrency`)
    runs in the normal gate.
  - `test_replay_million.py` (1,000 × 1,000) also needs `REPLAY_MILLION=1`, because the
    gate runs `slow` tests. It runs nightly and before merge, with a higher
    `REPLAY_CONCURRENCY`.
- **Load scenario (`tests/load/practice.js`, k6):** 1,000 VUs, each of which:
  - starts a 10-question chapter session and answers about every 40 s;
  - reads the dashboard and the weekly national leaderboard after each session.

  It has thresholds for every gate in §E that k6 can see (answer p95 < 150 ms and
  p99 < 400 ms, leaderboard p95 < 50 ms, zero 5xx, session start p95 < 200 ms).
  - DB time per answer (p95 < 25 ms) is read from the API's metrics or
    `pg_stat_statements` over the run.
  - The learners and their tokens come from a JSON file that the load-test deployment
    provisions.
  - It has not been run: there is no staging environment yet.
- **Rescoring benchmark (`tests/regression/test_rescore_benchmark.py`, marker `load`):**
  - It inserts with SQL 10,000 learners × 10 answers to one version, half of which the
    correction makes right.
  - It then runs the real correction path (QB publish → CMS → `prac.rescore_correction` →
    notify) while one other learner keeps saving answers through the service layer on its
    own connection.
  - Both run in one event loop, so the save latency includes the rescorer's Python time.
    That is a pessimistic figure for a separate API process.
- **Rescoring fixes found by the benchmark (changes step 11's job):**
  - **The problem:** a run took up to 1,000 answers in one transaction and spent about
    14 ms on each one locally.
    - It held the affected learners' notebook, ANL and GAM rows for 4–14 s.
    - An answer save from one of those learners hit its 2 s statement timeout. That blocks
      the answer path, which F.1 #7 forbids.
    - The 100k run would also have taken about 24 minutes.
  - **Learners per run:** each run is cut to its first 25 learners (`USERS`), always at a
    learner boundary, and the cursor continues from the last row taken.
    - The row batch is still 1,000 (`BATCH`, the C.12 `RESCORE_BATCH_SIZE`).
    - The learner cap bounds what one transaction locks. With 25 learners a run takes well
      under a second locally.
  - **Rewards per learner:** `gam.record_correction_reward(ctx)` became
    `record_correction_rewards(contexts)`, called once per (user, enrolment).
    - The totals and day rows are locked and credited once for all of that learner's +3s,
      instead of once per answer.
    - The idempotency key per answer and correction is unchanged.
  - **Measured at 20,000 answers locally:**
    - before: 285 s, and the live learner's save timed out;
    - after: 44 s, with save p95 48 ms and a worst case of 395 ms.
  - **Measured at 100,000 answers locally** (Colima PG17 on a laptop, 2026-11-28):
    - rescoring took 228 s, against the 600 s limit;
    - 6,585 answer saves ran during it, at p50 29 ms, p95 50 ms (limit 200 ms) and a
      worst case of 335 ms;
    - none timed out.

    These are local figures from one machine. They show that the job meets F.1 #7 here, not
    a production capacity.
