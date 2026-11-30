# Build 3 decisions (part 3)

Steps 7 and 8 (parts 1–2). Continues [`BUILD_03_DECISIONS_2.md`](BUILD_03_DECISIONS_2.md). Companion to
[`BUILD_03_REPORT.md`](BUILD_03_REPORT.md).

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
