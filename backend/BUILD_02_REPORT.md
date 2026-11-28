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
| 11 | `b02_13` permissions, authz matrix, OpenAPI snapshot, dev bank seed | — |

## Decisions and deviations

Every deviation from 06 is recorded, by step, in two companion files (each file stays within
the 200-line rule):

- [`BUILD_02_DECISIONS_1.md`](BUILD_02_DECISIONS_1.md): steps 1–4 (TAX, enrolments, answer
  keys, QB tables and authoring).
- [`BUILD_02_DECISIONS_2.md`](BUILD_02_DECISIONS_2.md): steps 5–11.

## Acceptance criteria (06 §F.1)

Filled in at step 11.
