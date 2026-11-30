# Build 3 decisions (part 4)

Step 8 (part 3) and step 9. Continues [`BUILD_03_DECISIONS_3.md`](BUILD_03_DECISIONS_3.md). Companion to
[`BUILD_03_REPORT.md`](BUILD_03_REPORT.md).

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
