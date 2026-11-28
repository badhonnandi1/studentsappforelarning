# Build 2 decisions and deviations: steps 5–11

Companion to [`BUILD_02_REPORT.md`](BUILD_02_REPORT.md). Steps 1–4 are in
[`BUILD_02_DECISIONS_1.md`](BUILD_02_DECISIONS_1.md).

### Step 5 (rendering)

- **Pins:** `katex 0.19.1` (released 2026-10-23) and `nh3 0.3.7` (2026-08-23), both at least
  two weeks old. `nh3 0.3.8` was skipped because it is too new.
- **`tools/katex-render` deviates from the 06 file table on `throwOnError`.**
  - The 06 file table says `throwOnError: false`. The CLI first renders with `true` so it can
    *detect* the error, then re-renders with `false`. The editor still sees KaTeX's red
    fallback, and the error message goes to `rendering_failures`.
  - Limits: `maxExpand: 1000`, `maxSize: 20`, TeX ≤ 5,000 characters, `trust: false`,
    `strict: "warn"`, and `output: "htmlAndMathml"` (MathML for screen readers).
  - A bad input line gives an error object, not a crash.
- **Authoring syntax:**
  - `$…$` is inline math, `$$…$$` is display math, and `\$` is a literal dollar. An
    unmatched `$` stays as text.
  - `![alt](media:{uuid})` is an image. Everything else is markup that the sanitiser filters,
    which keeps simple tables (QB-02).
  - Line breaks are kept as text; clients use `white-space: pre-line`.
  - 06 does not define this syntax, so it is recorded here for the importers (step 8).
- **Sanitiser (`nh3`, the Rust ammonia library):**
  - Tags: text and table tags, KaTeX's MathML, and the SVG subset KaTeX draws (`svg`, `path`,
    `line`, `g`, `rect`).
  - `script` and `style` are dropped together with their content. There are no `on*`
    attributes, no `href` anywhere, and no comments.
  - `style` keeps only the CSS properties KaTeX writes, so no `url()` can get through.
  - The only `src` allowed is `img src="media:{uuid}"`. The read path swaps it for a 10-minute
    signed URL in step 10; any other `src` (http, protocol-relative, data or relative) is
    removed.
- **Rendered shape:**
  - `rendered_html` holds the whole question face: `qb-stimulus`, `qb-body`, and for written
    types the `qb-parts` list of part prompts with their labels.
  - `rendered_options` is `[{label, html, column?}]`, and `rendered_explanation` is HTML.
  - Model answers and rubric text are not rendered (they are not shown to learners).
- **`content_sha256` now covers the part prompts as well as the content fields.** This is
  what one language renders into. Part and rubric text is NFC-normalised like the rest.
  - The text helpers moved from `authoring.py` to `services/text.py` (200-line rule).
- **The `qb.render` consumer** (job kind `consumer.qb.render`, queue `imports`):
  - It is the outbox consumer the 06 jobs table describes, registered through `@nfr.consumer`
    when the `qb` package is imported.
  - `registry.all_job_handlers` now imports every module before collecting handlers. Without
    that, NFR (listed first) would turn consumers into handlers before QB had registered its
    consumer.
  - **Idempotent:**
    - A version already `done` with every language rendered is skipped.
    - A language whose `(lang, content_sha256)` matches a finished render of another version
      (a copy-forward) reuses that HTML without calling Node.
    - `processed_events` deduplicates redelivered batches.
  - **Failures:**
    - A TeX error writes one `rendering_failures` row per field and sets
      `render_status = failed`, so the version is never selectable.
    - A re-render first resolves the version's open failures.
    - A renderer outage (Node missing, crash, timeout, garbage output) raises, so the worker
      retries the job.
  - The version's `qv:` cache entries are dropped after a render.
- **Concept notes (added; not in 06 §C.5):** `concept_notes.rendered_html` needs a writer.
  - Creating a note, or changing its text, emits `concept_note.ready_for_render`, an extra
    event type alongside `question.version_ready_for_render`. The same consumer renders the
    note.
  - A note has one text, so it renders as `bn`. Note TeX errors are logged only, because
    `rendering_failures` is keyed by question version.
- **Events:** `qb/contracts/events.py` registers the two render events.
  - `qb.request_render(session, question_id, version_id, now=)` is the public call CMS makes at
    submit and publish (step 6).
  - `question.published`, `question.corrected` and `question.retired` come with step 6.
- **Preview:** `qb.preview(session, lang, payload= | version_id=)` uses the same renderer under
  the `KATEX_TIMEOUT_MS` budget.
  - An outage is 503 `unavailable`; TeX errors come back as `warnings`.
  - The `:preview` route ships with the CMS question routes in step 6, as recorded for step 4.
- **Configuration:** a new settings part, `ContentSettings`, holds `KATEX_CLI_PATH` (relative
  to `backend/` unless absolute), `KATEX_NODE_BIN` (added, so tests can stand in a fake
  binary) and `KATEX_TIMEOUT_MS`. Step 5 changes `.env.example` as follows:
  - placeholders for these three settings;
  - nothing else.
- **Images and CI:**
  - `Dockerfile`:
    - `ARG WITH_NODE=0` selects `runtime-0` or `runtime-1`.
    - `runtime-1` apt-installs Debian's `nodejs` (20.19 on trixie) and copies
      `tools/katex-render` from a `node:20-slim` stage that runs `npm ci --omit=dev
      --ignore-scripts`.
    - It sets `KATEX_CLI_PATH` to the absolute path.
  - Verified locally with the classic builder: the image builds, `node --version` reports
    v20.19.2 running as uid 10001, and `\frac{1}{2}` renders inside the container.
  - `docker-compose.yml` adds `worker-node` (profile `workers`, `WITH_NODE: "1"`).
    - It could not be run here: this machine's `docker compose` plugin links to a removed
      Docker Desktop.
  - CI's test job and `scripts/check.sh` install Node 20 deps and run the CLI's `node --test`
    suite before pytest.

## Step 6: CMS workflow (`b02_10`)

- **Ownership:** CMS owns the workflow tables (`cms.workflow_events`, `key_verifications`,
  `review_assignments`, `editor_drafts`) and every check. QB owns the question rows: CMS
  moves them only with `qb.set_status(session, version_id, to, now=)` inside its own
  transaction.
  - QB emits `question.published`, `question.corrected` and `question.retired` from
    `set_status`, because QB owns those payload contracts and the rows they describe.
  - `set_status` also requests a render on `in_review` and `published`, and forgets cached
    versions on publish and retire.
- **Module edges:** `cms = ["qb", "tax", "ops", "nfr", "auth"]`.
  - `auth` gains `list_users_with_permission(session, permission)`, which returns
    `StaffGrantDTO` rows.
  - It leaves out super admins: they hold everything through the bypass, and the automatic
    queue should not route ordinary work to them. A super admin can still be assigned by hand
    or act on a pooled assignment.
- **Locking:** always the question row first, then the version (`qb.version_state(...,
  lock=True)`), so verify, publish, retire and new-version cannot deadlock each other.
- **Route permissions:** `staff_permission(p, any_scope=True)` accepts a grant for `p` in any
  scope. The CMS service then checks that the scope covers the question's primary node
  (`cms/internal/services/scope.py`).
  - Subject scope uses `tax.is_descendant`; track scope uses the node's track.
  - Tenant and batch scopes cover no bank content.
  - The default `staff_permission(p)` still needs a global grant, as before.
- **Blind read:** a verifier who may still enter the key gets the version without
  `answer_key`, `explanation` or `rendered_explanation`. That means an open verify or
  tie-break assignment of theirs, or a pooled one their grant covers, with no entry of theirs
  yet.
  - The explanation is hidden too (06 hides only the key), because an explanation usually
    states the answer.
  - CQ, short and essay have no automatic key. Their verifiers must see the model answers and
    rubric to confirm them, so nothing is hidden for those types.
  - `:preview` follows the same rule for a stored version.
- **Written types:** the verifier sends `{"confirm": true}`. Two confirmations from different
  people set `verified`; after the first, the next `verify` assignment opens and the result
  is `awaiting_confirmation`. That result value is not in 06's list.
- **Tie-break:** a verifier mismatch opens a `tiebreak` assignment for a third person,
  excluding the author and earlier verifiers.
  - If the tie-break matches the author, the version is verified.
  - Otherwise it goes back to `draft`, with a note saying whether the tie-break agreed with
    the verifier or with neither.
  - Leaving review cancels the question's remaining open verify and tie-break assignments.
- **Assignments:**
  - The SLA is 72 hours; 06 gives no figure.
  - Selection takes the fewest open assignments, then the one last assigned longest ago, then
    the user id, which works as a round robin.
  - With nobody eligible, the assignment is pooled (no assignee) and
    `cms.assignment_unassigned` tells the leads.
  - `POST /v1/admin/assignments` (lead) accepts kinds `review`, `verify` and `tiebreak` in
    this step. Error triage arrives with step 9. It cancels the open assignment of the same
    kind and replaces it.
  - The `review_assignments` queue index is `(subject_node_id, status, due_at)`, following
    01, not 06's `(subject_node_id, status, kind)`, because the queues sort by due date.
- **Rebalance job:** `cms.assignments.rebalance` runs every 15 minutes on `maintenance`.
  - It needs a new NFR slot helper, `nfr.every_minutes(n, prefix)`.
  - It moves open assignments untouched for 72 hours, and pooled ones, to the least-loaded
    other eligible person. With nobody else eligible, it leaves them as they are.
  - It cancels assignments whose question has no open version.
- **The verify race (06 §F.1):** 06 says both entries are recorded and one transition happens.
  That cannot hold together with 01's unique open `(question_id, kind)` assignment and 06's
  rule that a verifier without an assignment gets 403, since only one verifier can hold the
  assignment.
  - `tests/concurrency/test_cms_races.py` races two eligible verifiers on one pooled
    assignment.
  - Exactly one entry is written and one transition happens. The other caller gets 409
    (already verified) or 403, and the final status is deterministic.
  - A second test races two publishers: one gets 200 and the other 409.
- **Drafts:** autosave (`PUT …/draft`) is optimistic on `base_updated_at` (409
  `version_conflict`) and capped at 256 KB.
  - Autosaves are not audited, because drafts are private scratch space. The version created
    from a draft is audited.
  - `POST …/versions` uses the body's payload, else the caller's draft, else copies forward.
    It deletes the draft it used.
- **Coverage:** `status.py`, `transitions.py`, `verify.py` and `publish.py` are on the 95%
  critical-coverage list.
- **Open questions:**
  - A version sent back to `draft` by a tie-break cannot be edited in place: there is no
    update-version route in 06, and a new version is refused while an open one exists.
    Proposal: allow `POST …/versions` to replace a `draft` version that has verifications.
  - Retiring the published version while a v2 that supersedes it is in review leaves that v2
    unpublishable (409 `supersede_mismatch`) until it is rewritten.

## Step 7: search indexing, query, admin search and bulk

- **Indexer placement:** 06 puts the `search.index` job in NFR. NFR cannot import QB (it would
  be an nfr→qb cycle), so the consumer lives in QB (`qb/internal/services/search_index.py`).
  It writes through NFR's public `index_documents` and `set_document_status`.
- **Order-independent indexing:** the consumer reindexes per question, not per event.
  - Rows for non-live versions become `retired`. The live published version is upserted, one
    row per language.
  - Out-of-order or replayed events therefore converge on the same state.
  - It handles `question.published`, `question.corrected` and `question.retired`.
- **New event:** `question.nodes_changed` (`QuestionNodesChanged`). Node-map edits change
  what search filters on without creating a version, so the index needs a signal. This event
  is not in 06.
- **Document shape:** `platform.search_documents` follows 06 §E.
  - `node_ids` holds the direct nodes plus their ancestors, so a subtree filter is a single
    GIN overlap.
  - The direct nodes, the primary node and the filterable metadata go in `metadata` (jsonb,
    queried by containment).
  - `math_tokens` holds the canonical whole expression plus its compound subtrees, at most 64.
- **Ranking:** four candidate lists, each capped at 500, fused by RRF (k=60). The lists are
  the `simple` tsvector, trigram `word_similarity` on folded text, trigram on the Banglish
  romanisation (threshold 0.35), and maths-token overlap.
  - One hit is returned per version. Its language row is chosen by the filter's language,
    else bn.
  - The cursor is an offset into the fused order, which is stable for an unchanged index.
  - No claim is made about latency at scale here. The step-11 acceptance runs the
    2,000-question / 100-query check.
- **Admin search with `q`:** it only reaches indexed versions (published and retired).
  `status=draft` (or in-review) with `q` matches nothing. Without `q` it is a QB list of the
  latest version per question in every status, keyset-paged on `(updated_at, question_id)`.
- **Scope:** results stay inside the caller's `content.read` grants.
  - A subject grant is its subtree.
  - A track grant is the subtrees of the track's top-level nodes (new `tax.get_track_roots`).
  - A global grant or super admin is unrestricted.
  - Institution scopes see nothing: bank content has no tenant grant path yet.
- **Tenant filter:** `tenant_id` admits public rows plus that tenant's rows.
- **Bulk (`POST /v1/admin/questions:bulk`):**
  - Each question runs in its own savepoint. Failures are reported per item as
    `{ok: false, error: {code, message}}`, and the call returns 200 with `results`.
  - Tags and difficulty edit an open draft in place. Otherwise they copy the live version
    forward into a new draft, because published versions are immutable.
  - A version in review or verified is 409 `version_in_workflow`.
  - `map_nodes` / `unmap_nodes` change the question-level node map. They are audited as
    `cms.question.nodes_update` with before/after. Removing the primary node without naming
    a new one is 422 `primary_node_required`.
  - `retire` reuses `:retire` (it needs `content.publish`; a non-published question is 409
    `not_published`).
  - One summary audit row, `cms.question.bulk`, covers each call.
- **Coverage:** `math_canonical.py`, `query.py` and the CMS `search.py` (scope enforcement)
  are on the 95% critical-coverage list.

## Step 8: imports (`b02_08`), including `POST /v1/admin/nodes:import`

- **Placement (deviation from C.3):** QB owns the tables, parsers, row checks and the report
  file (`qb/internal/importers/`, `qb/internal/services/imports.py`). The routes and jobs live
  in CMS (`cms/internal/routes/admin_imports.py`, `cms/internal/jobs/imports.py`).
  - This follows step 6: committing writes drafts with workflow events, and checks the
    author's scope per row. Both are CMS concerns, and QB may not import CMS.
  - The tree import route lives in CMS too. It calls the new `tax.import_tree_in`, which
    runs in the caller's transaction; `tax.import_tree` now wraps it.
  - Job kinds keep the spec's names (`qb.import.validate`, `qb.import.commit`) plus
    `qb.import.tree`, all on the `imports` queue.
- **Readers:** one `readers.py` instead of four files (each reader is about 20 lines).
  - xlsx uses openpyxl in read-only mode. openpyxl parses with defusedxml when it is
    installed, so `defusedxml` is a direct dependency.
  - csv is UTF-8 (a BOM is accepted).
  - docx reads the first table in the document, with its header row first. Word equations
    are not read; authors write `$…$` LaTeX in cells, as in the editor.
  - json is an array. A flat object uses the row columns. An object with a `version` key is a
    full create-question body, and the job's defaults fill what it leaves out.
- **File limits:** these fail the whole job (`failed`, with `totals.error`) and import nothing.
  - `IMPORT_MAX_BYTES` (50 MiB) and `IMPORT_MAX_ROWS` (20,000) are settings.
  - An Office zip that expands past 200 MiB is refused.
  - A file carrying a VBA project (`vbaProject.bin` or a macro-enabled content type) is
    `macro_enabled`. This covers a `.docm` renamed to `.docx`.
  - A file that is not the format named is `unreadable_file`.
- **Row format:** headers are matched case-insensitively. A `mapping_profile` can rename
  columns and pick an xlsx sheet.
  - Options are `option_1..8`, labelled ka…chha.
  - The answer may be the label, the option number (Bangla digits too) or the Bangla letter.
    It must name an option the row has.
  - true/false accepts `true/false/সত্য/মিথ্যা` and similar.
  - fill-in blanks are separated by `||`, with alternatives separated by `|`.
  - numeric takes `3.5±0.1` or `50±2%`.
  - cq takes `part_1..4_bn` with default marks 1, 2, 3, 4; short and essay take one part.
  - **Matching questions import from JSON only**, as there is no sensible flat layout. A flat
    matching row is a row error saying so.
- **Validation:** every row runs the editor's checks. These are the same pydantic models,
  `validation.check`, node checks (`check_nodes`, a renamed `check_refs`) and the author's
  `content.author` scope on the primary node.
  - Errors are `[{loc, msg}]` per row, with the file line number (the header is line 1; a
    JSON item is its position in the array).
  - Node, board and scope checks are memoised per distinct node set inside one job.
  - The report is an xlsx (`row_no, status, errors`) at
    `import_report/<yyyy>/<mm>/<user>/<job>.xlsx`. The detail route signs it for 10 minutes.
- **Commit:** `POST …:commit` is 409 `not_validated` unless the job is `validated`, and 409
  `already_committed` once it is committing or committed.
  - Each run takes up to 200 `valid` rows (`FOR UPDATE SKIP LOCKED`). Each row runs in a
    savepoint: the transition check, `qb.create_question`, then a `draft` workflow event
    noting the job and row.
  - A full batch enqueues the next run in the same transaction, so a crash resumes from the
    rows still `valid`.
  - A row that fails at commit (a node removed since validation) is marked `invalid` with its
    error. It is never half-imported.
  - The last run sets `committed` and rewrites the report.
  - Audits: `cms.import.create`, `cms.import.commit`, and `cms.import.committed` with totals.
- **Actor in jobs:** the job stores the uploader's roles. Each run rebuilds the actor from
  those roles and the user's *current* grants, so a grant revoked mid-import stops the
  remaining rows.
- **Tree import:** `POST /v1/admin/nodes:import` takes `{syllabus_version_id, upload_key}`
  (purpose `tree_import`: CSV or JSON, 5 MiB). It returns 202 `{job_id}`, read through
  `GET /v1/admin/imports/{id}` (`kind = tree`).
  - The import is all-or-nothing, as in TAX. With row errors, the job is `failed` and the rows
    are listed.
  - `POST /v1/admin/imports` does not take `kind = tree`: a tree file has a different body
    (a syllabus version, not rights). The spec names both.
- **Visibility:** an import is visible to its uploader and to super admins; anyone else gets
  404. The detail route needs `content.author` or `curriculum` in some scope.
- **Upload purposes:** `import_file` and `tree_import` are staff-only. They need an admin SSO
  token with MFA plus `content.author` or `curriculum` in some scope. The upload key must be
  the caller's own (`<purpose>/<yyyy>/<mm>/<user>/…`), with the extension the kind names.
- **Dependencies:** `openpyxl 3.1.5`, `python-docx 1.2.0`, `defusedxml 0.7.1`, and
  `lxml >=6.1.3,<6.2`. lxml 6.2.0 is dated 2026-11-27, inside the two-week rule.
- **Deferred:** the duplicate check is B4 (per the spec).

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
