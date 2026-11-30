# Build 2 decisions and deviations: steps 9–11

Companion to [`BUILD_02_REPORT.md`](BUILD_02_REPORT.md). The decisions are split by step:
[`1`](BUILD_02_DECISIONS_1.md) (steps 1–4), [`2`](BUILD_02_DECISIONS_2.md) (5–6),
[`3`](BUILD_02_DECISIONS_3.md) (7–8) and [`4`](BUILD_02_DECISIONS_4.md) (9–11).

## Step 9: error reports

- **Migration order:** `b02_11` follows `b02_12`. The numbers come from the spec's table list
  and the steps landed in a different order; the chain is still linear.
- **`subject_node_id` (added column):** filled at create from the question's primary node
  (`scope.subject_of`). The queue filters on it and triage checks `content.triage` against it,
  the same way `review_assignments` works. A later re-tag does not move old reports.
- **`triage_breached_at` / `resolve_breached_at` (added columns):** these make the hourly
  `cms.error_reports.sla_check` job publish `cms.sla_breached` once per report per deadline.
  The job takes rows `FOR UPDATE SKIP LOCKED` in batches of 500 (20 batches at most per run).
  - Triage breach: still `open` past `triage_due_at`.
  - Resolve breach: `open` or `triaged` past `resolve_due_at`.
- **SLA hours:** `CMS_TRIAGE_SLA_H=24`, `CMS_RESOLVE_SLA_H=72`. The due times are set from the
  caller's clock at create. The column defaults (`now() + 24h/72h`) are only a fallback.
- **Create:** `cms.create_error_report(session, *, reporter_user_id, question_version_id,
  kind, text, now)` runs in the caller's transaction. The student route is B3.
  - The version must be published or retired, otherwise 404.
  - The text is optional, at most 1,000 characters, and moderated (context `error_report`).
    A block is 422 `moderation_blocked`.
  - Limit: 20 reports per reporter in a rolling 24 hours, else 429 `report_limit`. The spec
    gives no number; 20 is my choice.
  - Merging: when the question already has an open or triaged report, the new one is stored
    `merged` into the oldest of them. The queue shows one row per question with `count`
    (the report plus the ones merged into it).
- **Triage:** `POST /v1/admin/error-reports/{id}:triage` is idempotent and audited
  (`cms.error_report.triage`, with the note).
  - `accept`: open → triaged.
  - `reject`: open or triaged → rejected, resolution `no_change`.
  - `merge`: into a different open or triaged report on the same question, else 409
    `invalid_merge_target`. Reports merged into this one move to the target. Both rows are
    locked in id order.
  - Any other state is 409 `invalid_state`.
  - Resolution (`key_corrected`, `content_fixed`, `retired`) comes from the correction flow,
    which is not in this build's steps. The columns are ready for it.
- **Queue:** `GET /v1/admin/error-reports` has filters `status` (default open + triaged),
  `kind`, `subject_node_id`, `overdue` (past `triage_due_at`) and a keyset cursor on
  `(triage_due_at, id)`. Scope comes from the caller's `content.triage` grants.
  `scope.roots` (moved from search) now takes the permission.
- **Module edge:** `cms → com` is added for moderation. It is not in the 04 graph; com does not
  import cms, so there is no cycle.
- **Not done:** no `error_triage` review assignments are made for reports. The queue is the
  work list.

## Step 10: media

- **Storage:** MinIO through the S3 API in development and tests (decided 2026-11-28; no
  real S3 in dev). Checked files live in `S3_BUCKET_CONTENT`
  (`studyplatform-content-local`) as `media/{uuid7}/{sha256[:16]}`. Uploads stay in
  `S3_BUCKET_UPLOADS` under the existing owner-scoped key.
- **Presign purpose `question_media`:** staff only, `content.author` in some scope.
  - Types: png, jpeg, webp, svg, mp3 and ogg.
  - Caps: images 1 MB, SVG 200 KB, audio 5 MB.
  - The POST policy's `content-length-range` uses the type's cap: `UploadPurpose` gained
    `type_max_bytes` and `limit(content_type)`.
- **Confirm route (added; §D has none):** `POST /v1/admin/questions/{question_id}/media`
  takes `{upload_key, alt_text_bn?, alt_text_en?}` and returns 201 `{id, kind, mime, bytes,
  width, height, alt_text_*, question_version_id, placeholder, url}`. It is idempotent and
  audited (`cms.media.confirm`). The B9 media library (`/v1/admin/media`) is a different,
  later feature.
  - **Question scope:** the route is per question, not per version. A published question being
    edited has no draft version until the draft becomes one. The row goes on the working
    version (the open one, else the current one).
  - **References:** the body refers to `media:{id}`, which resolves against the question's
    media on any version, so a new version keeps its images without copying rows.
  - **Transactions:** the S3 read, check and copy run between two short transactions, so no
    connection waits on storage. A crash between the copy and the insert leaves an
    unreferenced object under an unguessable key. It is not cleaned up yet.
  - **Replay:** a replay returns the first response, whose signed URL may have expired.
    `GET /v1/admin/questions/{id}` now carries a `media` list signed afresh.
- **Checks** (`qb/internal/services/media.py`):
  - The bytes must match the extension: magic bytes for images and audio, a parse for SVG.
  - Images: at most 2,000 px on the longer edge (422 `image_too_large`).
  - Other failures are 422 `invalid_upload`.
  - `app/shared/image_header.py` gained WebP (VP8, VP8L and VP8X headers). Nothing is decoded.
- **SVG sanitiser** (`qb/internal/render/svg_sanitize.py`):
  - Parsing uses `defusedxml`, so DTDs and entities are refused.
  - The root must be `<svg>` in the SVG namespace.
  - Elements and attributes are allow-listed. `script`, `foreignObject`, `image`, `a`,
    `style`, animation and foreign-namespace metadata are dropped with their children.
  - Attributes are allow-listed too, so all `on*` handlers go.
  - `href` must be `#id`, and any `url(...)` must be `url(#id)`.
  - The `style` attribute is dropped rather than parsed. Presentation attributes cover what
    question diagrams need.
  - The cleaned tree is what gets stored.
  - mypy treats `defusedxml` like openpyxl (`ignore_missing_imports`). Its stubs package
    would be a new dependency.
- **Signed GET:** `qb.media_url(storage_key)` returns a presigned GET for
  `MEDIA_SIGNED_URL_TTL_S` (600). The test checks that the URL works and then expires against
  MinIO.
- **Publish check:** in `qb.set_status(... "published")`, every `media:{id}` in the version's
  text must be media of the same question (422 `media_unknown`). The text checked is the body,
  stimulus, explanation and options in both languages, plus the CQ subparts. Images and SVGs
  need `alt_text_bn` (422 `alt_text_required`). There is no route to edit alt text after
  confirming; re-confirming the upload with alt text adds a row with a new id.
- **Not done:** the student read path swapping `media:{id}` for signed URLs belongs with
  the student question reads (B3), using `qb.media_url`. Local bucket creation follows
  the existing practice (the tests create theirs).

## Step 11: permissions, authorisation matrix, OpenAPI, dev bank and acceptance

- **`b02_13`:** `b01_08` already seeded every content and curriculum code, with a default role
  map "until the content builds refine it". `b02_13` re-asserts the codes (insert if missing,
  each linked to `super_admin`) and adds one link: `reviewer` → `content.author`.
  - **Why:** in the content workflow (system design v2, steps 4 and 9) the reviewer moves
    drafts to review and writes the correction version. B1's map gave reviewers neither.
  - **Still safe:** a reviewer cannot verify their own version (service 403 and the database
    CHECK). Publishing needs `content.publish`, which reviewers do not have.
  - **Not granted:** `content.publish`, `content.lead`, `content.exam` and `curriculum` stay
    `super_admin`-only, because no role for them is defined in 01, 05 or the system design.
    Open question: a `content_lead` (publisher) role.
  - `auth/internal/permissions.py` stays the source of truth, and `test_rbac_seed` checks
    that the head equals it.
- **Authorisation matrix:** no change needed. `test_every_route_is_classified` already fails
  on any route missing from the table. All 33 B2 rows of 14 are served (checked against the
  OpenAPI document).
- **OpenAPI snapshot:** unchanged, since this step adds no routes.
- **Dev bank** (`scripts/dev_bank.py`, `scripts/seed_bank.py`):
  - 200 deterministic SSC Physics items, 20 of each type. They are in Bangla, with English
    on every fourth MCQ and numeric item, and TeX in most. They are samples, not content.
  - The seed publishes through the real CMS services, so assignment, blind verification,
    audit and the outbox events all run.
    - Four dev staff users with real role grants: an author, two reviewers and a publisher.
    - The publisher holds `super_admin`, since `content.publish` has no other role yet.
  - It runs in local and test only (`seed_dev.require_dev`). A rerun tops the bank up to 200.
- **§F.1 #2, locally:** `tests/tooling/test_seed_bank.py` takes the 200 to selectable by
  feeding the outbox to the render and search consumers. It uses the service path, not xlsx;
  the xlsx import is covered by the step 8 tests. The staging run waits for staging.
- **Search fixes found by the acceptance check (§F.1 #6):** the first run scored 95/100.
  Bangla, Banglish and misspelt queries were 25/25 each, and maths was 20/25. Two causes:
  - A bare formula query also ran the three text lists, which match stray LaTeX letters and
    digits. A distractor found by two of them outranked a target that was first in the maths
    list. Now a query that reads as a whole formula is ranked by the maths list alone, and
    all four lists run only when that list finds nothing.
  - `a/b` and `\frac{a}{b}` were different forms. The canonicaliser now parses `/` and
    `\div` as `\frac`. Documents indexed before this change keep the old `a/b` tokens until
    they are reindexed; there is no deployed index yet.
  - After the fixes: 100/100. The query file was written before the fixes and has not been
    edited since. Both fixes are general, not tuned to particular queries.
  - The check measures ranking quality only and makes no latency claim.
- **Housekeeping:** this decisions file was split into 2, 3 and 4 to keep each within 200
  lines. `check_file_length.py` does not scan the backend root, so it did not catch it.
