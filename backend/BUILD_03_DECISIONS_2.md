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

### Step 7 (part 1): session completion and the session reward

- **`POST /v1/practice/sessions/{id}:complete`** (owner, T-write): one transaction locks the
  session, computes the summary from its answers, stores it on `practice_sessions.summary`,
  sets `completed` and publishes `session.completed`. Completing again returns the stored
  summary with 200. An abandoned session is 409 `session_not_open` (07 gives only "409").
- **Summary fields (07 names them, I define them):**
  - `score` is the percentage of the session's items answered correctly.
  - `skipped` is every item not answered correct or wrong, except written answers waiting
    for self-marking (step 10).
  - `marks` (the sum after negative marking) appears in Test mode and under negative marking;
    `negative_loss` (marks lost to wrong answers) only under negative marking.
  - `xp_earned` is the session's XP by ledger keys: its answers' attempt and correct XP and
    the +10. The cleared +5 (keyed by question) and the daily goal (keyed by day) are left
    out, as in the answer replay.
  - Test mode reveals every answer here (`results`), with one batched version read and one
    ledger read for their XP.
- **The session reward** (`gam.record_session_completed`):
  - +10 when the session has at least `session_min_answers` (5) stored answers.
  - It is uncapped (clock case 15, `tests/modules/gam/test_session_rewards.py`), it counts
    toward the day's goal and can reach it, and it never counts the streak day.
  - Its day is the Dhaka date of completion.
  - The day/goal/totals credit moved from `answer_rewards` into `day_credit.credit`, so
    both paths share it.
- **Savepoint failure:** as for answers, a GAM failure rolls back only the savepoint. The
  summary then carries `reward_pending: true` (a field 07 does not list) and
  `gam.session_completed` is enqueued with the whole context. GAM can rerun it without a
  PRAC loader. The ledger key and crediting only new rows make a retry award nothing twice.
  The stored summary keeps the pending state; the rewards summary shows the repaired XP.
- **`session.completed` payload (07 names the event, not its fields):** `session_id, kind,
  mode, item_count, answered, correct, wrong, skipped, score, xp_earned,
  completed_dhaka_date`. It has no PII.
- **`next`** is the "tomorrow" card's `{kind, node_id}`, ranked with the session's subject
  (see part 2 for the rule).
- **`answer_result.py`:** the learner's `AnswerResult` moved out of `answer_save` so the
  completion can reveal answers in a batch.

### Step 7 (part 2): home, papers and concept notes

- **Path states (07 names them, I define them):** the enrolment's chapters in TAX order
  (depth first, siblings by `(sort, stable_key)`).
  - `done`: 100% ANL coverage.
  - `locked`: no access (`pay.allowed_nodes`).
  - `current`: the first open chapter not done.
  - `free`: every later open chapter.
  - `progress_pct` is the chapter's coverage.
- **"Tomorrow" ranking** (07 §B.4 gives the order):
  1. `review_mistakes` for the subject with the most open mistakes (the session's subject on
     the finish screen), `count` = open entries capped at `DEFAULT_COUNT` (10);
  2. `weak_topic`: the first weakest topic (ANL, 10+ attempts) the learner can open, count 10;
  3. `next_topic`: the `current` path chapter, count 10;
  4. else `next_topic` with no node and count 0.
- **`GET /v1/home`:**
  - With no `enrolment_id`, the learner's oldest active enrolment is used. Someone else's,
    or none, is 404 `enrolment_not_found`.
  - `enrolment` is `{enrolment_id, track_id, track_name, exam_year}` (07 names the field only).
  - `mistakes_open` counts open entries in the enrolment's subjects.
  - `countdown` is `{exam_name, days}`: the track's name and the days to the exam date
    for the enrolment's year (not below 0), `null` without a TAX date.
  - `rewards` is GAM `summary_small`. `banners` is `[]` until B6.
  - It is one read transaction.
- **Papers:**
  - The listing returns exactly the 07 fields, from published platform papers. A paper with
    no `paper_tracks` row is open to every track.
  - Order is year descending then id descending, with a `(year, id)` cursor.
  - The detail (07: "without questions") adds `kind`, `exam_name` and `track_ids`.
  - QB gained `list_papers` / `PaperListing` with a counted `question_count`.
- **Concept notes:** published platform notes only, else 404. Without access to the note's
  node (ancestors included, as `allowed_nodes` does) it is 403 `forbidden` with
  `details.upgrade`, the session-start rule. These routes are T-read: 14 §1.7 has no
  separate content tier.
- **Language:** titles follow `Accept-Language` (`en…` → English, else Bangla), as in the
  catalogue; home uses the enrolment's `version_lang`.

## Step 8: leaderboards

### Step 8 (part 1): boards, rebuild, rollover and the read

- **Module edge:** GAM now reads AUTH (`gam = ["ops", "nfr", "auth"]`). AUTH gained
  `get_board_profiles` (first name, institution name by language, district, institution,
  visibility), `get_board_opt_outs` and the batch `get_enrolments`. No phone, full name or
  photo crosses the edge. AUTH does not depend on GAM, so there is no cycle.
- **Boards:**
  - Key: `lb:{period}:{period_key}:{track_id}.{exam_year}:{audience}:{audience_id}`.
  - Periods: weekly (Saturday 00:00 Dhaka; key = ISO week of Saturday + 2 days, e.g.
    `2026-W49`), monthly (`YYYY-MM`) and all time (`all`). The period is chosen by the
    ledger row's `recorded_at` (07 C12; clock case 2).
  - Audiences: national, plus district and institution when the profile has them, so a
    reward lands on 3 to 9 boards. The audience is the profile at apply time. The friends
    board is computed at read from the national board, not stored per user.
  - TTL: weekly boards expire 35 days after the period closes, monthly 400 days, all time
    never.
- **Exactly-once apply (`apply.lua`):**
  - Each board has a marker sorted set of the ledger positions `(recorded_at, id)` applied in
    the last hour. An entry is applied when it is newer than the highest position minus that
    window and is not in the marker; ZINCRBY and the marker change in one script.
  - A retry, or an out-of-order batch inside the hour, counts once.
  - **Known hazard:** the relay has no settle lag, so a transaction that commits more than an
    hour after its `recorded_at` (well past the 2 s statement timeout) arrives below the
    window and is skipped. The rebuild corrects it, and the rollover rebuilds the closed
    period before it snapshots, so frozen boards are exact. Step 13's audit compares
    Redis with the ledger.
  - Hidden users (`board_flags.hidden_from_boards`) are not applied. Opted-out users are
    applied and filtered at read, so they still see their own rank.
- **Redis loss:** when the all-time national board's marker is new and the batch's users
  already had XP before it, the consumer enqueues `gam.board.rebuild` for the track's three
  current periods (deduped per period and hour).
- **Rebuild (`gam.board.rebuild`):**
  - Streams each hash partition's XP rows in the period by keyset pages and plans them with
    the consumer's own rules (current profiles), so the rebuilt state equals the
    incremental one (tested over live keys and after a flush).
  - Writes temp keys, then one MULTI renames them in, reseeds the markers and deletes the
    period's boards that no longer have rows (for example a learner hidden since).
  - It then replays the last 10 minutes through the script to recover increments that
    landed on the old keys during the scan. The markers keep that exactly-once.
- **Rollover (`gam.board.rollover`):**
  - Runs daily at 00:05 Dhaka. On Saturday it closes the week; on the 1st it closes the
    month.
  - The closed period is rebuilt from the ledger first, then the top 100 of every national
    and district board is written once to `leaderboard_snapshots` as `[{user_id, xp}]`
    (`ON CONFLICT DO NOTHING`; a rerun changes nothing). 01 does not snapshot institution
    or friends boards.
  - Names are hydrated at read, so an opt-out after the close is respected.
- **`GET /v1/leaderboards`:**
  - Query: `track_id`, `exam_year` (required), `period` (default weekly), `audience`
    (default national), `period_key` (default current; a future key is 422
    `invalid_period_key`). It is T-read.
  - Rows are `{rank, first_name, institution_name, xp, is_self}` only.
  - `me` is `{rank, xp, neighbours (±5 visible learners), visible}`.
  - `board` is `{period, period_key, audience, label, closes_at}`. `label` is
    `self_reported` on institution boards. `closes_at` is `null` for a closed period.
  - Opted-out learners are left out of everyone else's lists and ranks, but appear in
    their own view, ranked as if visible. A hidden learner sees `rank: null`.
  - District or institution without that profile field is 422 `profile_incomplete`.
  - A closed period reads the snapshot. Its institution and friends boards are empty.
  - Equal XP keeps the sorted-set order.
- **Boards per reward:** 07 §C.3 says "9–12 boards per reward". That count includes friends;
  friends are computed at read, so this build writes at most 9 (3 periods × national,
  district, institution), and 3 when the profile has neither district nor institution.

### Step 8 (part 2): friends

- **Code:** 8 symbols from `23456789A-HJ-NP-Z` (01's CHECK), from `secrets`. It is issued on
  the first `GET /v1/friends/code`, as 01's "created lazily" says. A code collision retries.
  `qr_payload` is `app://friends/add?code={code}`, using the `app://` deep-link scheme from 01
  `notifications.deep_link`.
- **Rotation:** `POST /v1/friends/code:rotate` (T-write) returns the new code, and the old one
  stops working. 14 has no rotation route, but 01 says the code is "rotated on request" and
  07's test list rotates it, so I added this one route.
- **Add (`POST /v1/friends {code}`):**
  - The code is trimmed and upper-cased. A malformed or unknown code is 404
    `friend_code_not_found`. The owner's own code is 422 `self_friend`. A live link is 409
    `already_friends`.
  - 200 live friends on either side is 409 `friend_limit`. 07 gives the cap but no code.
  - The pair is stored once (`user_a_id < user_b_id`). A removed link is revived with a new
    `since`.
  - Both users' advisory locks are taken in a fixed order, so the cap holds under
    concurrent adds.
  - `Idempotency-Key` is optional (14: O). A replay returns the stored 201.
- **Daily cap:** every add attempt, failed or not, increments the Redis counter
  `gam:friend_adds:{user_id}:{yyyymmdd}` for the Dhaka day (01: "failures are counted"). The
  21st attempt is 429 `friend_add_limit`, with `Retry-After` set to Dhaka midnight. The user
  id is not PII, so the key is not hashed.
- **Remove:** `DELETE /v1/friends/{user_id}` sets `removed_at` and is always 204. Removing
  someone who is not a friend changes nothing, and the response does not reveal whether a
  link existed.
- **List:** `GET /v1/friends` returns `{items: [{user_id, first_name, institution_name,
  since}]}`, newest link first, through `auth.get_board_profiles`. The institution name
  follows `Accept-Language`.

### Step 8 (part 3): board flags and GAM admin

- **Signal:** `answer.recorded` gains `rapid_guess: bool` (PRAC's `RAPID_GUESS` answer flag).
  It is a boolean with no PII. GAM reads the event type as a literal string, because its
  module edges do not include PRAC.
- **Counting:** the `gam.board.flags` consumer counts the rapid guesses in a batch. It adds
  them to `flag_count` and to `recent`, a jsonb map of counts per Dhaka day that keeps the
  last 7 days, keyed by the answer's `effective_dhaka_date`. `board_flags` gained three
  columns for this: `last_flag_at`, `recent` and `updated_at`. It also gained a partial index
  on hidden users. 01 §3.13 lists only the counter, and this is the 7-day window that 07 asks
  for.
  - The row is created with ON CONFLICT DO NOTHING and then locked FOR UPDATE.
- **Auto-hide:** when `sum(recent)` reaches `boards.auto_hide_flags_7d`, the learner is
  hidden with the reason `auto_rapid_guess`.
  - The threshold comes from the rule set in force (seeded at 20).
  - XP is never changed (C12); only the boards change.
  - Old answers replayed later count by their effective date, so a backlog older than 7 days
    does not hide anyone.
- **Board membership:** the boards change through the `gam.board.member` job, which runs
  after the commit and reads the committed row.
  - A hidden learner is ZREM'd from the current-period boards that their ledger rows map to.
  - A shown learner has their totals re-planned and re-set. Their positions inside the apply
    window are added to the markers, so redelivered entries are not counted twice.
  - Closed periods keep their snapshots. The read leaves currently hidden learners out of
    those snapshots, and ranks close up.
  - This is a targeted step rather than a full rebuild per decision, so one review does not
    rescan every partition.
- **Review:**
  - `POST /v1/admin/gam/flags/{user_id}:decide {hide, reason}` requires `gam.review` and an
    `Idempotency-Key`, and it is audited as `gam.board_flag.decide` with the reason.
  - It sets `reviewed_by` and `reviewed_at`.
  - Showing a learner clears `recent`, so 20 new flags are needed to hide them again. Without
    this, a reviewed learner would be re-hidden by the next single flag.
  - A user with no row returns 404 `flag_not_found`.
  - `GET /v1/admin/gam/flags?hidden=` lists the most recently flagged first, with a keyset
    cursor on `(last_flag_at, user_id)`.
- **Rules (`POST /v1/admin/gam/rules`, `gam.rules`):**
  - The body is `{effective_from, rules}`. The version is max+1 under an advisory lock.
  - The full RuleSet is validated (strict, extra fields forbidden) and stored without
    `version` or `effective_from`, matching the v1 seed.
  - `effective_from` must be at or after the next Dhaka midnight, else 422
    `invalid_effective_from`. A version that starts at the same moment is 409
    `duplicate_effective_from`.
  - Audited as `gam.rules.publish`. The process cache is cleared, and other processes pick
    the version up within the cache's 60 s TTL, which is before it takes effect.
- **Rebuild (`POST /v1/admin/gam/boards:rebuild`, `gam.rules`):**
  - The body is `{period, period_key?, track_id?}`, and the response is 202 `{job_id}`.
  - A `track_id` with no exam year rebuilds the boards for every year of that track, so
    `plan` and the rebuild's SCAN now accept the bare track id.
  - A period that has not started is 422 `invalid_period_key`.
  - The request has no dedupe; `Idempotency-Key` covers retries.
  - Audited as `gam.boards.rebuild`.
- **Seeding:** in tests, staff hold `gam.review` and `gam.rules`. The real seeding is in
  b03_13 (step 14).

### Step 9 (part 1): inbox, push and preferences

- **Module edges:** PLAN keeps its edges (`nfr`, `ops`). AUTH, PAY, EXAM and PAR import PLAN,
  and GAM and PRAC will too, so PLAN cannot import them back. Locale and minor status come
  from a `RecipientLoader` (`plan.contracts.recipients`) that AUTH registers at startup, the
  same pattern as the grants loader. It returns locale and `is_minor` only, never a phone
  number or a name.
- **Templates:** an inbox template's first line is the title and the rest is the body, so
  `templates` keeps one `body` column (01). `notify` renders both languages into
  `title_bn/en` and `body_bn/en`. The inbox follows `Accept-Language` and the push follows
  the recipient's locale. b03_11 seeds `gam.streak_at_risk`, `prac.correction` and
  `plan.generic` in bn and en.
- **Dedupe:** the dedupe key goes through `processed_events`, as 01 and 07 say, via a new
  NFR public function `nfr.claim_once(session, scope, key, now)`.
  - Its `event_id` is UUIDv5 of `{user_id}:{dedupe_key}`, under consumer
    `once:plan.notify`.
  - That table's key includes its daily partition date, so a claim holds for the UTC day.
    Keys that can repeat across days include the date (`remind:{user}:{date}`).
- **Delivery:** `notify` writes the inbox row and enqueues `plan.push.deliver` (queue
  `notify`) in the caller's transaction. No `notification.created` event is published,
  because its only consumer is this job in the same module.
  - The job locks the notice row, so concurrent runs of one notice never double-send.
  - It reads preferences and quiet hours when it runs, writes one `deliveries` row per
    token, and skips tokens that already have a final row.
  - A retryable failure (429, 5xx, network, open breaker) leaves the row `pending` and
    re-enqueues the job with backoff of 1, 2, 4 and 8 minutes. After 5 rounds the row is
    `failed`.
  - The job never raises: raising would roll back the rows of tokens that were already sent.
  - `suppressed_quiet_hours` is not used, because a held push is a later job, not a row.
- **Quiet hours:**
  - Minors: non-critical pushes are held from 22:00 to 07:00 Dhaka. Their own quiet hours
    also apply, and they cannot turn the hold off.
  - Everyone: the 01 default of 22:00–07:00 applies to adults too, until they change it.
    `quiet_start/quiet_end: null` turns quiet hours off (stored as equal times). Setting
    only one of the two is a 422.
  - Windows can chain: 21:00–23:00 followed by the minor hold releases at 07:00.
  - `is_critical` bypasses quiet hours but not `push_enabled: false`.
- **Categories:**
  - The API toggles `streak`, `exam`, `results`, `content` and `payment` map to the stored
    categories, with `results` covering `result` and `correction`.
  - `payment` and every category without a toggle (`system` carries security notices) are
    always on. `payment: false` is a 422 `category_always_on`.
  - Opt-outs and `push_enabled` affect the push only. The inbox row, the record, is always
    written.
- **Push tokens:**
  - `platform` android and web are both stored as `fcm` (01's CHECK is `fcm`/`apns`).
  - The token is stored with `encrypt_field` and found by SHA-256. A token is a long random
    value, so an unkeyed hash reveals nothing and no new PII hash key is needed.
  - Registering a known token moves it to the caller, which matches 07's "an existing token
    is reassigned".
  - `DELETE` removes the row. Another user's token is a 404.
- **FCM adapter:**
  - It signs an RS256 service-account JWT with `FCM_CREDENTIALS`, the JSON stored as a
    secret, and caches the access token until a minute before expiry.
  - A 401 drops the token and retries once. `UNREGISTERED`/404 invalidates the token.
  - 429 and 5xx are retried. Other 4xx responses are `failed`.
  - The `fcm` circuit breaker guards the calls.
  - `PUSH_BACKEND=fake` is refused in staging and prod, like `SMS_BACKEND`.
- **Retention:** partition maintenance keeps `notifications` for 6 months and `deliveries`
  for 3 (01).

### Step 9 (part 2): countdowns, study hour, reminders, template editor

- **New edges:** `plan → tax` (exam dates), `gam → plan` (reminders) and `prac → plan`
  (PRAC registers its answer hours). None of these makes a cycle: PLAN still imports only
  NFR, OPS and TAX.
  - The countdowns read enrolments through an `EnrolmentLoader` that AUTH registers.
  - The study-hour job reads hours through an `AnswerHours` provider that PRAC registers.
  - Both are declared in `plan.contracts.sources`, the same pattern as the recipient loader.
- **Countdowns:** `GET /v1/countdowns` returns one item per active enrolment.
  - `track` is `{id, code, name}`, with the name following `Accept-Language`.
  - A track without an exam date for that year returns `starts_on` and `days_left` as
    null and `is_confirmed: false`.
  - `days_left` counts Dhaka days and never goes below 0, like the home card.
- **Study hour:** `plan.study_hour.compute` runs at 03:00 Dhaka.
  - It computes `mode()` of the Dhaka hour of `effective_at` over the last 14 Dhaka days;
    ties go to the earlier hour.
  - It batches 1,000 users per job by user id, reading `ix_attempt_answers_user_day`.
  - It is a pure upsert. A learner with no answers in the window keeps their hour.
  - There is no benchmark of this query yet; step 13 measures it.
- **PLAN API:** 07 names `get_usual_study_hour`. It is exposed as the batch
  `get_usual_study_hours(session, user_ids)` and `users_with_study_hour(session, hour,
  after, limit)`; the second serves `ix_preferences_study_hour`, so the hourly job reads one
  hour's users, not every streak.
- **Reminders:**
  - Every hour at hh:00, `gam.reminders.schedule` takes the users whose usual hour is the
    next hour and keeps those with `current_length > 0` and nothing counted that Dhaka day.
  - For each, it enqueues **`gam.reminders.send`** at that hour, with dedupe key
    `remind:{user}:{date}` until the end of the Dhaka day (07 §C.7).
  - `gam.reminders.send` is a GAM job instead of `plan.schedule_notify`, so the streak is
    checked again when the reminder is due. A learner who studied in the last hour gets
    nothing.
  - The notice expires at the end of that Dhaka day, so a push held by quiet hours is
    dropped and not delivered the next morning.
  - Users without a learned hour get no reminder; no default hour is invented.
- **Template editor:**
  - `POST /v1/admin/templates` creates a template at version 1; an existing
    `(code, lang, channel)` returns 409 `template_exists`.
  - `PATCH /v1/admin/templates/{code}` takes `{lang, channel, body, version}`. `version` is
    the version being replaced; a stale one returns 409 `version_conflict`.
  - Validation:
    - Placeholders must be `{snake_case}` (422 `invalid_placeholder`).
    - SMS bodies fit in 2 segments (422 `template_too_long`).
    - An inbox body's first line is its title and must not be empty
      (422 `template_title_missing`).
    - A patch may drop placeholders but not add them (422 `placeholders_changed`), because
      senders pass a fixed set of parameters.
  - Both routes are audited (`plan.template.create` and `plan.template.update`) and need
    Staff `plan.templates` with an `Idempotency-Key`.
  - Each write clears this process's template cache; other processes pick up the change
    within 60 seconds.

### Step 10: PRAC personal

- **Migration `b03_06`** runs after `b03_11`: the numbers are 07's, the order is the order in
  which the steps were built.
- **Folder delete:** `bookmarks.folder_id` is `ON DELETE CASCADE`. 07 §D.2 says deleting a
  folder deletes its bookmarks, which overrides 01's `SET NULL`. An unfiled bookmark of the
  same question is a separate row and stays.
- **Uniqueness:** `UNIQUE NULLS NOT DISTINCT (user_id, question_id, folder_id)` (PG15+). A
  question has at most one unfiled bookmark and one per folder. `PUT` is idempotent and
  returns the existing row with its original `created_at`.
- **Limits:**
  - Folder names are 1–40 and notes 1–2000 at the API (07). The DB CHECKs allow 60 and
    4000 (01), which leaves room to relax the API limits without a migration.
  - At most 50 folders per user (01); one more returns 422 `folder_limit`.
  - Folder names are unique per user (409 `folder_exists`).
  - Folder writes take a per-user advisory lock, so the count and name checks cannot race.
- **Seen rule (not in 07):** a question can be bookmarked or noted only after it was served
  in one of the learner's sessions or answered by them. Otherwise it is 404
  `question_not_found`. Without this rule, any question id would return its snippet, which
  would leak paid stems.
- **Deletes** of a bookmark or note are scoped to the caller and return 204 even when there
  was nothing to delete.
- **Bookmark list:** `GET /v1/practice/bookmarks` without `folder_id` lists every folder and
  the unfiled bucket, newest first.
  - The keyset is `(created_at, id)`.
  - `snippet` is the current version's snippet in the reader's language, falling back to
    Bangla, read in one batched QB call (`qb.current_rows`).
  - Another user's `folder_id` is 404 `folder_not_found`.
- **Notes on the session payload:** `QuestionPayload.note` is filled by one batched PK read
  each time the session is read (01 §3.9). New dicts are built so the cached payload is
  never changed.
- **Mistakes list:** `GET /v1/practice/mistakes` lists open entries, oldest `last_answer_at`
  first, with keyset `(last_answer_at, question_id)`.
  - `subject` is `{id, name}`, with the name in the reader's language.
  - `counts_by_subject` covers all open entries (not just the page), largest first.
- **Error reports:** `POST /v1/questions/{question_id}/error-reports` hands off to
  `cms.create_error_report`, which applies moderation, the daily limit of 20 and the
  merge-into-open rule.
  - The path's question must own `question_version_id`, otherwise 404.
  - `text` is capped at 500 at the API.
  - `Idempotency-Key` is optional, as it is for folder creation (14: O).
  - The response is `{report_id, status}`. A report that CMS merges into an open report
    for the same question keeps its own id and returns status `merged`.

### Step 11: CMS-04a practice rescoring

- **Where things live:** CMS owns `cms.corrections` (`b03_12`), the resolve route and the
  status route. PRAC owns the job that rewrites scores. CMS imports neither PRAC, ANL nor
  GAM (R-03): the two talk only through events.
  - CMS emits `correction.created`.
  - PRAC answers with `rescoring.progress` and `rescoring.completed`, which the
    `cms.rescoring` consumer writes back to the correction row.
- **One correction per (old, new):** the unique key on `(old_version_id, new_version_id)`
  makes resolve and the `cms.corrections` consumer of `question.corrected` share
  `open_correction`.
  - Whichever comes first inserts the row and emits `correction.created`; the other only
    links the report (`error_report_id` where null) and gets the same id.
  - `question.corrected` with `key_changed: false` opens nothing.
- **Resolve API (07 §D.6):** the API resolutions map onto the B2 CHECK values:
  `fixed_typo` and `explanation_fixed` → `content_fixed`, `not_an_error` → `no_change`,
  `key_corrected` → `key_corrected`.
  - `new_question_version_id` is required for `key_corrected` and refused for the others
    (422).
  - **Successor rule (not in 07):** the version must be published and be the direct
    successor of the reported one (`supersedes_id`), otherwise 422 `invalid_correction`.
    The same key is 422 `key_unchanged`.
  - Only an open or triaged report can be resolved (409 `invalid_state`). The
    resolve is audited (`cms.error_report.resolve`) and idempotent.
- **What is rescored:** practice answers (`practice_learn`, `practice_test`) pinned to the
  old version.
  - Written answers are marked by people, so they are left alone. Exam answers are B5.
  - **Known limitation:** answers pinned to an earlier version in a chain of corrections
    are not followed; each correction rescoring covers its own old version.
  - The new score uses the new key, the old version's marks and the session's
    `negative_marking`.
  - The "old" side of an adjustment is the newest earlier adjustment, else the stored
    score, so chained corrections of one answer stack correctly.
- **Batches and resumability:** the job walks the 64 `attempt_answers` partitions in turn,
  1,000 rows per run (07 §B.4; §A's 5,000 is not used), keyset on `(user_id, id)`.
  - The cursor travels in the next job's payload, and each run is one transaction.
  - A run killed mid-batch rolls back whole and is retried from the same cursor.
  - `score_adjustments` is `ON CONFLICT DO NOTHING` on `(user_id, answer_id,
    correction_id)`, and only rows written now have effects, so a replay changes nothing.
    The test kills the second batch and checks that the totals come out exact.
- **Effects of a changed answer (v2 §5.5):**
  - The Mistake Notebook entry is recomputed (both directions).
  - ANL is rebuilt for the (user, enrolment) from its facts (`anl.apply_rescore`), since
    `recent` depends on answer order. The facts builder (`prac.anl_facts`) is reused by
    the step 13 rebuild audit.
  - An answer that became correct gets +3 `key_correction`
    (`gam.record_correction_reward`), keyed per (answer, correction). It lands on the
    Dhaka day of the rescoring and outside the daily cap, and it touches no streak.
    Rapid guesses get nothing, since they earned no correct XP to begin with.
  - XP is never taken back on a downward correction.
- **Notices:** after `rescoring.completed`, `prac.rescore_notify` pages through the users
  whose result changed, 1,000 per run. Each gets one `prac.correction` notice with the
  number of their changed answers, deduped on `correction:{id}`.
- **Throughput:** the per-user ANL rebuild is the expensive part. No capacity figure is
  claimed until the step 13 benchmark (100k answers).

### Step 12: Telemetry

- **Intake (`POST /v1/events:batch`, User, T-write, 202):** the batch must hold 1 to 100
  events (422 otherwise). Each event is then checked on its own and a bad one is reported
  as `{index, reason}` while the rest are kept.
  - `unknown_type`: not one of the five allow-listed types.
  - `invalid`: the event fails its schema.
  - `props_too_large`: `props` is over 2 KB as compact JSON.
- **`props` shape (not in 07):** a flat object of scalars. Keys are snake case (≤ 40
  characters); values are strings (≤ 200 characters), numbers, booleans or null. Nested
  objects are `invalid`. This keeps free text and nested personal data out of the event log
  ("events carry no PII").
- **Body cap:** 64 KB through the body-limit middleware (`PATH_LIMITS`). B1 had put
  `/v1/events:batch` under the 1 MB batch limit, which was tightened here; the middleware
  test now checks both limits.
- **Enrichment:** user id, device session id (the token's `sid`) and the receipt time. The
  raw `X-Device-Id` is not copied.
- **Stream:** `XADD telemetry:stream MAXLEN ~ 2,000,000` (01 §3.17) in one pipeline, with
  nothing in Postgres. When Redis is unreachable the batch gets 503 `unavailable` so the
  client may retry it (best-effort, 01 §3.17).
- **Flush (`nfr.telemetry.flush`, `maintenance`, every minute):** the job reads through
  the `flush` consumer group, up to 20 reads of 5,000 entries a run. Each read becomes one
  zstd Parquet object, `telemetry/date=…/hour=…/flush-{first}-{last}.parquet`, in the
  events bucket (MinIO in dev).
  - `XACK` happens only after the object is stored.
  - Entries a dead run left unacknowledged are claimed again after 5 minutes idle, so
    delivery is at least once. The stream id is kept in each row so readers can drop
    duplicates.
  - Unreadable entries are logged and acknowledged.
  - The stream is trimmed below the oldest pending entry, or below the last delivered one
    when nothing is pending.
- **Outbox events** (`answer.recorded`, `session.completed`) already reach the event log
  through the B1 relay; nothing changed there.
- **Test ordering note:** `tests/core/test_request_context.py::test_access_log_has_route_template_not_raw_path`
  fails when run serially after `tests/modules/nfr` plus `tests/core` with `-p no:randomly`.
  It fails the same way with this step's changes removed, so the order dependency is older
  than this step. The xdist gate does not hit it.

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
