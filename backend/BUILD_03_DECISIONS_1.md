# Build 3 decisions (part 1)

Companion to [`BUILD_03_REPORT.md`](BUILD_03_REPORT.md).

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
