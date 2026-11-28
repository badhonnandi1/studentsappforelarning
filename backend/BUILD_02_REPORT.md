# Build 2 report

Branch `build/02-content`, cut from `main` at the end of Build 1 (`b51ec0f`). One commit per
06 §C.1 step; large steps go in parts. The specification is
[`../docs/implementation/06_build_02.md`](../docs/implementation/06_build_02.md).

**Precondition not met (06 §0):** Build 1's staging items are still open: there is no staging
environment yet, so the PgBouncer run, real providers and the F.5 manual checklist are pending.
Build 2 goes ahead locally and its own staging checks wait for the same environment.

## Progress

| Step | Scope | State |
|---|---|---|
| 1 | TAX: `b02_01`–`b02_02`, tree service, copy-forward, cached public reads, admin API, seed | done |
| 2 | AUTH-05 enrolments (`b02_03`), `profiles.board_code` FK | done |
| 3 | QB answer-key types, validators, comparators | done |
| 4 | QB models (`b02_04`–`b02_09`) and services | done (CMS question routes and draft autosave in step 6; media confirm in step 10) |
| 5 | KaTeX Node CLI, render job, preview | — |
| 6 | CMS workflow (`b02_10`), blind verification, publish | — |
| 7 | Search indexing and query (`b02_12`) | — |
| 8 | Imports (`b02_08`), including `POST /v1/admin/nodes:import` | — |
| 9 | Error reports (`b02_11`), SLA job | — |
| 10 | Media | — |
| 11 | `b02_13` permissions, authz matrix, OpenAPI snapshot, dev bank seed | — |

## Decisions and deviations

### Step 1 (TAX)

- **`ltree` without sqlalchemy-utils.** `models/ltree_type.py` is a `UserDefinedType` that casts
  to and from `text` in SQL, so asyncpg needs no codec. It is registered for reflection so
  `alembic check` sees no drift. Labels are node ids as 32 hex characters (06 §C.3).
- **Subtree move** is one `UPDATE … SET path = :new_parent || subpath(path, depth - 1)` over
  `path <@ :old`. Only a parent at the same depth is accepted (06 §C.4), so depths and level
  codes never change in a move.
- **`syllabus_versions.updated_at` (addition).** Every tree edit locks the version row and moves
  `updated_at` (always strictly later), which serialises edits per version and gives the tree
  cache key `tax:tree:{id}:{updated_epoch}` and the tree ETag.
- **Year range.** Requests accept 2020–2045, the DB check from 01 §4.6, not 14's 2000–2100,
  so a 422 comes back instead of a check-constraint 500.
- **Drafts for staff (addition).** `GET /v1/admin/tracks` and
  `GET /v1/admin/syllabus-versions/{id}/tree` (Staff `curriculum`) show drafts and inactive
  nodes. The public reads stay auth-free and cacheable at the edge.
- **`depth` and `root`.** `depth` counts levels below the root, or below the top when no root
  is given, so `?root=X&depth=1` is X plus its children. With no depth, the whole tree is sent
  when it has ≤ 5,000 visible nodes and three levels otherwise. A node is publicly visible only
  when it and every ancestor are active.
- **`If-Match` on `PATCH /v1/admin/nodes/{id}`.** The node ETag comes from the `ETag` header
  and the `etag` field of every admin node response.
- **Track levels.** Besides the documented 409 while a version is active (`levels_locked`), a
  change that drops a `(depth, level_code)` still used by nodes is a 409 (`levels_in_use`). That
  rule keeps "level_code = track_levels[depth]" true.
- **Version status.** Any change to `active` or `retired` is allowed, and activation needs at
  least one node. A retired version refuses node edits (409 `version_retired`).
- **Idempotency** is required on the three POSTs (R in 06 §D.1). PATCH and PUT are naturally
  idempotent and are audited.
- **Tree import.** `services/tree_import.py` is all-or-nothing and idempotent. A changed parent
  is a row error, since moves go through the editor. The seed uses it now. The
  `/v1/admin/nodes:import` route needs `qbank.import_jobs` and comes with step 8.
- **Module edge `tax → nfr`** (added to `module_edges.toml`): the idempotency record commits in
  the same transaction as the write, as in B1's admin routes.
- **Seed content** (`seed/curriculum/*.yaml`, `scripts/seed_curriculum.py`):
  - The SSC 2028 pilot is active. Physics has the 14 NCTB textbook chapters; the other subjects
    are skeletons.
  - The humanities pilot subject (History of Bangladesh and World Civilisation) and the topic
    level are content work. I did not invent chapter lists. The curriculum team imports them
    (06 §A: trees are authored by curriculum experts).
  - HSC, Class 6–8, five admission and three job tracks get the top two levels as drafts. All
    names and subject lists need expert confirmation before launch.
- **PyYAML** became a direct dependency (it was only transitive), plus `types-pyyaml` for mypy.
- **Fixed B1 test dates.** Four B1 test files pinned `NOW` to 2026-11-27 or 2026-11-28. Test
  databases only get outbox partitions from the current day, so those tests started failing on
  the next calendar day. They now use today's date at the same time of day.

### Step 2 (AUTH-05 enrolments)

- **Group rule.** A track whose depth-1 level is `group` (SSC, HSC) needs `group_code`, and it
  must be an active depth-1 node of the pinned syllabus version (`422 group_required`,
  `unknown_group`). Other tracks refuse a group (`422 group_not_applicable`). The column also
  has a `CHECK` limiting it to science, business and humanities. TAX gained
  `get_top_level_keys()` for this.
- **Syllabus version.** Enrolling needs an *active* version for the exam year; a draft or
  missing one is `422 no_syllabus_version`. A missing or inactive track is 404.
- **One active enrolment per (user, track, year).** This is the partial unique index from
  01 §3.2. The service locks the user row, so two concurrent requests from one account
  serialise and the second gets `409 already_enrolled`.
- **`closed_at` (addition).** Set when an enrolment is closed. A check keeps `status = active`
  equivalent to `closed_at IS NULL`. A closed enrolment refuses further changes
  (`422 enrolment_closed`); the student enrols again instead.
- **PATCH** changes only the fields sent. Another user's enrolment is 404. `GET` lists active
  enrolments first, then the rest, newest first.
- **`Idempotency-Key`** is optional on `POST /v1/me/enrolments` (O in 14 §3.2).
- **`enrolment.created`** carries `track_id`, `syllabus_version_id`, `exam_year`, `group_code`
  and `version_lang`. `user_id` and `track_enrolment_id` go on the envelope.
- **Public API.** `auth.get_active_enrolments(session, user_id)` returns `EnrolmentDTO`s,
  oldest first.
- **Board FK.** It is added `NOT VALID` and then validated in the same migration, so a stored
  code that is not one of the 11 seeded boards fails the migration loudly instead of being
  cleared. `PUT /v1/me/profile` now checks the code through `tax.board_exists()` and returns
  `422` (field `board_code`), not an integrity error.
- **Not audited.** Enrolment is a student's own write, like the B1 profile; the event records it.

### Step 3 (QB answer-key types)

- **Keys carry their `type`; responses do not.** `answer_key` JSON is a pydantic discriminated
  union on `type`, and `parse_key(type, data)` also checks that it matches the question's type.
  Responses use the B3 wire shapes from 07 §D (`{selected}`, `{value}`, `{text}`, `{pairs}`,
  `{bool}`, `{blanks}`), which carry no type, so `parse_response(type, data)` picks the model.
  `Response` is a plain union of those six models, not a discriminated one.
- **MCQ keys** (single, multi-statement, stimulus) are `{"correct": [label]}`, a one-item list.
  This follows 01's example (`{"correct":["ga"]}`) and the `{selected: [label]}` response.
  Comparison uses sets, so it ignores order. A multi-statement question's options are the
  combinations ("i and ii" …), so its key is still one label (06 §C.4).
- **Labels** are 1–8 lower-case Latin letters, digits or Bangla characters (`ka`, `a`, `ক`, `i`).
- **Written types** (CQ, short, essay) store `{"type": …}` only. Model answers and rubrics live
  in `cq_subparts` and `rubric_points` (01 §3.6), and their checks (CQ subparts sum to marks,
  rubric sums) are step 4's `validation.py`. For these types `keys_equal` is always true:
  verification is a confirmation, and CMS asks for two of them for CQ.
- **Fill-in:** 1–10 blanks, each with 1–5 accepted answers of up to 200 characters that must
  differ after normalisation. The blank limit is mine; 06 gives only the per-blank count.
  Normalisation reuses `shared.bangla_text.normalise` (NFC, zero-width removed, Bangla digits
  to ASCII, case, whitespace). Every blank must be right. A response with a different number of
  blanks is wrong; one with every blank empty is a skip.
- **Matching:** 2–10 pairs, one-to-one. All or nothing at P0. `partial_matching=True` exists for
  later: marks per correct pair, with no deduction.
- **Numeric:** `value` plus exactly one of `tolerance_abs` (≥ 0) or `tolerance_rel` (0–1, a
  fraction of `|value|`; a zero value cannot take a relative tolerance). The arithmetic is
  `Decimal`, so 0.3 ± 0.1 accepts 0.4 exactly, and the boundary is inclusive. For verification,
  two keys agree when each value is inside the other key's tolerance.
- **Negative marking** is the marks deducted per wrong answer (0.25 or 0.5, as in 07's
  `negative_marking.per_wrong`), not a fraction of the question's marks. The two are the same
  for the usual 1-mark MCQ.
- **Booleans are strict**, so `"yes"` is not `true`.
- **`Score`** is `(outcome: correct|wrong|skipped|manual, marks_awarded)` plus an `is_correct`
  property; written answers are `manual` with `None` marks.
- **Critical-path coverage (addition).** `question_types.py`, `key_compare.py` and `scoring.py`
  are on the 95% list, since they decide marks. They are at 100%.

### Step 4 (QB tables and authoring)

- **Names where 01 and 06 differ.** Question types follow 06 and the API (`short`, `fill_in`),
  not 01's column comment (`short_answer`, `fill_blank`). Bloom levels follow 01
  (`higher_ability`), not the API example's `higher`. Marks are `> 0` (06 §C.4), not 01's `>= 0`.
- **One published version per question in the database.** 01's partial index
  `(question_id) WHERE status = 'published'` is made unique. That also enforces R8 (two
  concurrent publishes) at the DB level. The selectable index `(status, render_status,
  index_status)` covers 06's `(status)` index, so there is no separate one.
- **The trigger** (`b02_09`, `qbank.forbid_published_update`) also rejects INSERTs into
  `qv_content`, `cq_subparts` and `rubric_points` of a published or retired version, so no
  language, part or rubric point can be added after publish. A frozen version's status may only
  go `published → retired`. It raises `restrict_violation`.
- **Columns not in 01:** `import_jobs.mapping_profile jsonb` (06 §D.2 sends `mapping_profile`);
  CHECKs `paper_items.position >= 1` and `papers.total_marks > 0`; paper items and tracks
  cascade with their paper. `questions.family_id` has no FK until B7 creates
  `question_families`. `questions.is_canary` (in 01's summary table but not in its column list)
  is left out until a build uses it.
- **`rendering_failures`** is indexed on `(question_version_id) WHERE resolved_at IS NULL`. 01
  gives `(resolved_at) WHERE resolved_at IS NULL`, which indexes only nulls; the version id
  serves both the open-failures list and the per-version lookup.
- **Stored keys are canonical:** `answer_key` holds the parsed key with its `type`, so two
  spellings of one key compare and hash the same.
- **Content per type:**
  - MCQ types take 2–6 options, with the same labels in both languages.
  - Matching options carry `column: left|right`; the pairs must map every left item to exactly
    one right item.
  - Other types take no options.
  - CQ takes 1–6 parts. Short and essay take exactly one part, which holds the model answer and
    rubric (01 keeps model answers in `cq_subparts`). Other types take no parts.
  - Each part needs `prompt_bn` (01 `NOT NULL`; 06's example leaves it out).
  - Text is NFC-normalised before it is stored and hashed. `content_sha256` is the SHA-256 of
    the canonical JSON of body, options, stimulus and explanation.
- **One open version at a time.** 06 gives 409 "if a draft version already exists"; this
  applies to any open version (draft, in review or verified), code `open_version_exists`.
  Without a body, a new version copies forward the newest published or retired version.
- **Where workflow lives.** QB's authoring functions run in the caller's transaction and write
  no `workflow_events`: `qb` may not depend on `cms` (`module_edges.toml`: `cms → qb`). So the
  question admin routes that combine both (create, get with workflow and draft, versions, draft
  autosave) are CMS routes in step 6. They call `qb.create_question` and `qb.new_version` and
  add the workflow event in the same transaction. Papers and concept notes stay QB routes.
- **Media confirm** moves from step 4 to step 10, with the rest of media.
- **`qv:` cache holds selectable versions only.** 06 §C.6 caches published versions, but
  `render_status`, `index_status`, `difficulty_computed` and `status` (on retire) still change
  after publish and are in the DTO. Only published, rendered and indexed versions are cached.
  `qb.forget_versions` drops all six forms (`bn`/`en`/`all` × `k`/`nk`); retire (step 6) and
  re-render (step 5) call it. `lang` is `all` in the key when no language is asked for.
- **`get_versions`** keeps the order asked and leaves unknown ids out. `get_rubric` is
  `get_versions(..., include_key=True)` until a caller needs a separate function.
- **`get_selectable_versions`** takes a frozen `SelectableFilter` and returns small
  `Candidate` rows ordered by version id (at most 5,000), for PRAC's policy. Node filters
  expand subtrees through `tax.get_subtree_ids` (`qb` may not read `curriculum`). `tenant_id=None` reads the platform bank only; a tenant reads the
  platform bank and its own questions.
- **Papers** go draft → published (needs an item) → retired; else 409 `invalid_transition`.
  **Concept notes** are edited in place (a text change clears `rendered_html`); they go
  draft ↔ in review → published → retired, and back to draft.
- **Edges:** `qb → ops, nfr` (audit and idempotency); `tax.get_subtree_ids` is new.

## Acceptance criteria (06 §F.1)

Filled in at step 11.
