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
