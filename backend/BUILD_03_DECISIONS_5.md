# Build 3 decisions (part 5)

Steps 10–12. Continues [`BUILD_03_DECISIONS_4.md`](BUILD_03_DECISIONS_4.md). Companion to
[`BUILD_03_REPORT.md`](BUILD_03_REPORT.md).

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
