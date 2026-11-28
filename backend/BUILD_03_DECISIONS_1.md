# Build 3 decisions (part 1)

Companion to [`BUILD_03_REPORT.md`](BUILD_03_REPORT.md). Continued in [`BUILD_03_DECISIONS_2.md`](BUILD_03_DECISIONS_2.md) from step 5.

## Before step 1

- **Branch base:** 07 §0 expects Build 2 merged to `main`. Build 2 is complete locally on
  `build/02-content` (`901bd8f`) but has not been pushed, since pushing waits for the owner.
  `build/03-learning-loop` is therefore branched from `build/02-content`. Once Build 2 is
  merged, this branch rebases onto `main` with no conflicts expected.
- **Content precondition:** staging does not exist yet. The dev seed bank (200 questions,
  `scripts.seed_bank`) stands in, as 07 §0 allows.

## Step 1: PAY catalogue, entitlements, quotas, trials

- **Module edges:** `pay` gains `nfr` (outbox, idempotency), `ops` (audit) and `auth`
  (the exam year of an "until exam" product comes from the user's active enrolment).
- **Scope `all`:** added to `product_grants.scope_type` so one grant row covers every track
  (the seeded premium plan). Other scopes are as 07 lists them.
- **`products.trial_days`:** a product offers a trial only when this is set (1–60).
  `uq_entitlements_trial` (partial unique on user and product where `source = 'trial'`)
  makes "one trial per user per product" hold under a race; the loser gets 409 `trial_used`.
- **Free plan:** it is the absence of an entitlement, defined only by `quota_policies` rows
  with `plan_code = 'free'`. There is no free product row.
- **Premium seed:** seeded as `draft` at price 0, with 30 days and a 7-day trial. Pricing waits
  on decision D2, so it is not on sale until an admin sets a price and activates it.
- **Quota features:** `questions`, `ai_messages`, `photo_solves`, `live_exams`. A NULL
  `limit_value` means unlimited. A user is on the paid limit for a feature when an active
  entitlement grants that feature by name. Limits can be rescheduled by adding a row with a
  later `effective_from`, so past limits stay explainable.
- **No `expired` status:** an entitlement is `active` or `revoked`; expiry is computed from
  `ends_at`, so no job is needed to flip rows.
- **"Until exam":** ends at Dhaka midnight after the first exam day (`starts_on`) of the
  holder's active enrolment in the product's track. If the date is unknown, the grant is
  refused with 422 `exam_date_unknown`, and 422 `exam_passed` if that end has passed.
- **Gifts:** when `beneficiary_user_id` is set, only the beneficiary gets access. The buyer
  gains nothing from it.
- **Access cache:** `pay:grants:{user}` lives for 30 s. It is dropped after commit by the
  writer and again by the `pay.access_cache` consumer on `entitlement.changed`. If Redis is
  down, access is read from Postgres.
- **Quotas with Redis down:** `questions` fails open (practice keeps working, unmetered), the
  others fail closed with 503, since they cost money (AI) or are scarce (live exams).
- **Quota recount:** when the counter key is missing, the owning module recounts from its
  own rows through `pay.register_recounter`. PRAC registers the answer count in step 3; until
  then a missing counter starts from 0.
- **Quotas outside a transaction:** `consume_quota` runs before the caller's answer
  transaction (07 §B.4) and opens a short read transaction of its own if none is open.
- **Admin lists not built:** 07 §D.4 documents only create and update for products and quota
  policies, so no admin GET routes were added.
- **`pay.catalogue` permission:** seeded with the other Build 3 permissions in `b03_13`
  (step 14). Tests grant it directly.

## Step 2: PRAC sessions, policy, composers and payload

- **Module edges:** PRAC also reads `tax` (nodes, tree order), `auth` (the enrolment), and uses
  `nfr`/`ops` from step 3 on. Added to `module_edges.toml`.
- **QB additions for learners:** `Candidate` gains `bloom_level` and `primary_node_id`;
  `SelectableFilter` gains `question_ids`, `source_unit` and `source_exam_name`. New reads
  `get_paper`, `get_concept_note`, `concept_note_for` and `get_primary_nodes`. The node map
  stays out of the cached version DTO because curators bulk-edit it.
- **Access is the primary node's:** an item opens when its primary node is free by ancestry or
  covered by a node, syllabus-version or track grant (`pay.allowed_nodes`, one summary per
  start). Secondary nodes never widen access.
- **403 vs 422:** too few open items gives 403 `forbidden` with `details.upgrade` (active
  products of the track, `pay.offers_for_track`) when the bank alone would reach the minimum;
  otherwise 422 `too_few_candidates` with `details.available`.
- **Minimums:** 5 items for lesson, custom, chapter and weak topic; 1 for textbook, past paper,
  mistakes and similar. Lessons are capped at 8.
- **Optional `count`:** not in 07 §D.1. Chapter, weak-topic and mistakes sessions accept
  `count` (5–100, default 10; mistakes up to 100) so the client can size them like custom.
- **Lesson level not enforced:** level codes differ per track, so `lesson` takes any node of
  the enrolment's syllabus version and draws from its subtree.
- **Lesson slots:** recall = bloom knowledge/comprehension; application =
  application/higher_ability (2–3); past paper = source kind board/admission/job/school; a
  slot the bank cannot fill is topped up from the topic by the policy until five.
- **Policy ties:** blake2b of `client_session_id` and the version id, so a replay composes the
  same order and two learners see different ones. An unrated item sorts as difficulty 3.
- **History before step 3:** `history.last_attempts` and `open_mistakes` return nothing until
  `attempt_answers` and `mistake_entries` exist, so a `mistakes` session is 422 for now.
- **Textbook order:** depth-first TAX order of the primary node (siblings by `sort`), then
  version id; at most 100 items.
- **Past papers:** only published platform papers of the enrolment's track (or untracked);
  others are 404 `paper_not_found`. Items keep paper order, drop non-selectable versions and
  ones the learner cannot open; mode defaults to test and the limit is the paper's duration.
- **Language:** content comes in the enrolment's `version_lang`, falling back to the first
  stored language.
- **Lite mode:** `X-Lite-Mode` or `?lite=1` (or `lite` in the start body) sends
  `media_ref: "media:{id}"` instead of a signed URL. An oversized lite payload is logged, not
  refused.
- **Not found, not forbidden:** another user's enrolment or session is 404 so ids do not leak.
- **Abandon:** idempotent on an abandoned session; 409 `session_completed` on a completed one.

## Step 3: attempts, effective time, notebook and answer save

- **Hash partitions:** `migrations/helpers/partitions.py` gains `hash_partitions_sql` (children
  `_p00`…`_p63`), and the metadata check's partition-name pattern accepts two digits as well as
  the range dates.
- **Answers are append-only for the app:** `app_rw` loses DELETE and TRUNCATE on
  `attempt_answers` and every partition (UPDATE stays for the one-time self-mark of step 10).
- **`context` values:** the CHECK lists every context up to B9 now (`exam_*`, `duel`) so later
  builds need no constraint swap.
- **Notebook index:** `ix_mistake_entries_user_open (user_id, subject_node_id, last_answer_at
  DESC) WHERE status = 'open'` as in 01 §3.9 (07 names the columns differently).
- **Effective time:** the 01 rule only: `last_server_sync + monotonic_since_sync_ms`, accepted
  when no later than receipt + 2 min and no earlier than receipt − the window; otherwise
  receipt, flagged `late_sync` when evidence was sent but too old. `answered_at` is audit
  only: no "agrees within 2 min" condition and no 422 for a far-future wall clock, so a skewed
  device clock never rejects or moves an answer. The window is `PRAC_EFFECTIVE_WINDOW_H`
  (default 6, max 72).
- **Flags:** 1 rapid guess (time < max(3 s, 15% of the estimate)), 2 late sync, 4 retired
  version, 8 AI item, 16 self-marked, 32 repeat suppressed (8–32 are set by later steps).
- **Per-user answer ids:** the same `answer_id` from two users is two rows (07 §C.4 over v2's
  409). Another user's session is 404 `session_not_found`.
- **Replay first:** a stored `(user, answer_id)` is returned before any check or quota take,
  so a replay after the session closes still succeeds. A different body logs
  `answer_replay_mismatch` with the id only. New answers are 201, replays 200; an
  `Idempotency-Key` header is optional but must equal `answer_id` (422
  `idempotency_mismatch`).
- **Quota:** one QUESTIONS unit is taken before the transaction and refunded on a replay or any
  failure (so rejected answers cost nothing). PRAC's `startup()` hook registers the recount, which
  counts answers by effective Dhaka date.
- **Checks added (not listed in 07):** 409 `session_not_open`; 404 `item_not_in_session`;
  409 `item_already_answered` (one answer per item per session; practice again in a new
  session); 422 `invalid_response` and `lang_unavailable`; 409 `time_limit_passed` when the
  effective time is past `started_at + time_limit_s + 30 s`.
- **Negative marking:** the session's per-wrong marks go to `qb.score_response`; a skip
  scores 0.
- **Written items:** stored with `context = written_self`, `scoring_source = self`,
  `is_correct` NULL and 0 marks; the notebook ignores them until the self-mark (step 10).
- **Notebook:** recomputed in the answer transaction under a per-(user, question) advisory
  lock plus the row lock, so concurrent devices serialise even before a row exists (R2). A skip
  counts as wrong; `cleared_at` is the effective time of the second correct answer after the
  last wrong one; a question never answered wrongly has no row; transitions are `added`,
  `reopened`, `cleared` or `unchanged`. If adjustments turn every wrong answer right, the entry
  stays and is cleared. The subject is the primary node's `subject`-level ancestor (else the
  tree root).
- **Adjustment reads:** the "latest adjustment wins" read lives in
  `attempts.scored_for_question` for now; `repositories/adjustments.py` (insert) arrives with
  rescoring in step 11.
- **Learn result before GAM:** `xp_awarded` 0, `reward_pending` false, `streak` and `goal`
  null until step 6. The answer key in the result carries its `type`.
- **Session view:** lists the answers so far; a Test session shows only ids until it
  completes.

## Step 4: ANL projections, dashboard, readiness, weak areas, rebuild

- **Migration order:** `b03_07` follows `b03_05`; `b03_06` (bookmarks, notes) is written in
  step 10 against the head at that time, so revision ids are not in file-name order.
- **Module edge:** ANL → AUTH (enrolment ownership for the dashboard). ANL → GAM for the
  streak is added in step 5; until then the dashboard streak is zeros.
- **ANL never reads `practice`:** `anl.AnswerFact` (user, enrolment, primary node, outcome,
  time, effective time and Dhaka date, first answer of its session) is what PRAC passes to
  `record_answer` and, as a sequence, to `rebuild_user`. PRAC wires both in step 6.
- **One delta function:** `deltas.State.add` is the rule; the transaction applies the same
  deltas as `INSERT … ON CONFLICT DO UPDATE` increments, the rebuild folds them in memory.
  `rebuild_user(compare=True)` returns the differing rows (`topic:<id>`, `day:<date>`) without
  writing; otherwise the (user, enrolment) rows are replaced in the caller's transaction.
- **Outcomes:** correct, wrong, skipped and pending (a written item before its self-mark).
  Pending counts in `daily_study` (answers, time) and in the node's time, not in attempts.
  `attempts = correct + wrong + skipped` is a CHECK.
- **`recent` column (not in 01):** `topic_progress.recent` holds the last 50 outcomes on each
  node ('1' right, else '0') so readiness can use "the last 50 answers per chapter" without
  reading attempts. Of 07's "last 30 days or last 50 answers" the 50-answer form is used.
  Live order is commit order, so a rebuild feeds facts by `received_at`, id.
- **`daily_study.sessions`:** +1 on the first answer of a session, on that answer's day.
- **Readiness rule (`readiness-v1`):** over the `chapter`-level nodes; weight =
  `marks_weight` (all chapters weigh 1 when none has one); coverage = share of the chapter's
  leaf topics attempted; accuracy = right share of its last 50; score = 100·Σ w·cov·acc / Σ w;
  the reported `recent_accuracy` is the weighted mean over chapters with attempts.
- **Tree and totals:** the tree is every active node of the enrolment's syllabus version (by
  `sort`, then key) with attempts and accuracy (null when unattempted); totals sum the root
  rows; study time is the last 7 and 30 Dhaka days including today.
- **Weak areas:** leaf nodes with ≥ 10 attempts, lowest accuracy first, ties to more attempts;
  `limit` 1–20, default 5.
- **Deferred:** `recompute_for_answers` (rescoring) lands with step 11; the weekly 1% audit job
  with the jobs of step 12. Both reuse `rebuild_user`.
