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
| 3 | QB answer-key types, validators, comparators | — |
| 4 | QB models (`b02_04`–`b02_09`) and services | — |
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

## Acceptance criteria (06 §F.1)

Filled in at step 11.
