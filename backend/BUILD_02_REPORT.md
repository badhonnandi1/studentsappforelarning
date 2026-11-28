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
| 5 | KaTeX Node CLI, render job, preview | done (the preview route comes with the CMS question routes in step 6) |
| 6 | CMS workflow (`b02_10`), blind verification, publish | done |
| 7 | Search indexing and query (`b02_12`) | done |
| 8 | Imports (`b02_08`), including `POST /v1/admin/nodes:import` | done |
| 9 | Error reports (`b02_11`), SLA job | done |
| 10 | Media | done |
| 11 | `b02_13` permissions, authz matrix, OpenAPI snapshot, dev bank seed, §F.1 checks | done |

## Decisions and deviations

Every deviation from 06 is recorded, by step, in four companion files (each file stays within
the 200-line rule):

- [`BUILD_02_DECISIONS_1.md`](BUILD_02_DECISIONS_1.md): steps 1–4 (TAX, enrolments, answer
  keys, QB tables and authoring).
- [`BUILD_02_DECISIONS_2.md`](BUILD_02_DECISIONS_2.md): steps 5–6 (rendering, CMS workflow).
- [`BUILD_02_DECISIONS_3.md`](BUILD_02_DECISIONS_3.md): steps 7–8 (search, imports).
- [`BUILD_02_DECISIONS_4.md`](BUILD_02_DECISIONS_4.md): steps 9–11 (error reports, media,
  permissions, dev bank, acceptance).

## Acceptance criteria (06 §F.1)

Checked at step 11 against the local stack (Postgres 17, Redis, MinIO). Staging does not
exist yet, so #2 holds locally only.

| # | Criterion | State | Evidence |
|---|---|---|---|
| 1 | All B2 endpoints exist, D contracts covered by API tests | met | All 33 build-2 rows of 14 are served (checked against the OpenAPI document); every route is in `tests/modules/auth/test_authz_matrix.py`; API tests in `tests/modules/{cms,tax,qb}` |
| 2 | Pilot workflow: 200 questions → published → rendered and indexed → selectable | **local only** | `tests/tooling/test_seed_bank.py`: 200 questions, 20 per type, all selectable through `qb.get_selectable_versions`. It uses the service path; xlsx import is covered by `test_imports*.py`. The staging run is pending |
| 3 | No API or `app_rw` SQL path modifies a published version | met | `tests/modules/qb/test_immutability.py` |
| 4 | Author-equals-verifier refused by the service (403) and the DB | met | `test_blind_verification.py::test_refusals`, `::test_database_rejects_author_as_verifier` |
| 5 | Unknown-rights questions cannot be published (service and DB) | met | `test_publish.py` (`rights_unknown`), `test_immutability.py::test_unknown_rights_cannot_be_published` |
| 6 | ≥ 95 of 100 fixture queries find their item in the top 10 of a 2,000-question bank | met: 100/100 | `tests/modules/nfr/search/test_acceptance.py`. The first run scored 95/100 (maths 20/25); two general fixes followed (decisions 4, step 11). No latency claim |
| 7 | All fixture TeX renders or is recorded in `rendering_failures`; no worker crash | met | The 200-question dev bank renders with 0 failures; bad TeX is recorded, not fatal (`test_render_job.py`) |
| 8 | Coverage ≥ 85% overall, ≥ 95% on the critical files | met | 97.92% overall. scoring, key_compare, verify, publish and transitions are at 100%; `math_canonical` 98.9%; `status` 95.7% |
| 9 | `scripts/check.sh` green, 200-line rule, boundaries | met | 996 passed. Ruff, mypy, import-linter, boundaries, line length and the KaTeX Node tests are all green |

Open for F.5: the staging run of #2 and the F.4 manual checklist, a publisher (`content_lead`)
role, and the curriculum experts' sign-off on the SSC tree.
