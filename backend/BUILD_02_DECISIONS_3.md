# Build 2 decisions and deviations: steps 7–8

Companion to [`BUILD_02_REPORT.md`](BUILD_02_REPORT.md). The decisions are split by step:
[`1`](BUILD_02_DECISIONS_1.md) (steps 1–4), [`2`](BUILD_02_DECISIONS_2.md) (5–6),
[`3`](BUILD_02_DECISIONS_3.md) (7–8) and [`4`](BUILD_02_DECISIONS_4.md) (9–11).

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
