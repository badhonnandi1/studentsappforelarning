# Build 3 decisions (part 7)

Step 14. Continues [`BUILD_03_DECISIONS_6.md`](BUILD_03_DECISIONS_6.md). Companion to
[`BUILD_03_REPORT.md`](BUILD_03_REPORT.md).

### Step 14: permissions, self-mark, authorisation matrix, OpenAPI, acceptance

- **`b03_13` permissions:** `gam.review`, `gam.rules`, `pay.catalogue` and `plan.templates`.
  - They are granted to `super_admin` only, as `b02_13` did for codes without an agreed role.
  - **Open question:** should `ops_admin` get `gam.review` (board flags) or `plan.templates`?
    07 does not say. Granting them is one migration once it is decided.
- **A missing endpoint found by the step-14 contract check:**
  `POST /v1/practice/answers/{id}/self-mark` (14 §3, 07 §D.1, 01 §3.9). Steps 3–13 stored
  written answers (`cq`, `short`, `essay`) as `scoring_source = self` with `is_correct` NULL,
  but nothing ever marked them.
  - **Body:** one mark per part of the pinned version, `0 <= marks <= part.marks`, with
    rubric point ids of that part. Otherwise 422: `parts_mismatch`, `marks_out_of_range` or
    `unknown_rubric_point`.
  - **`is_correct` is true only for full marks.** 01 has no partial state, and a part that
    lost marks should keep the question in the Mistake Notebook.
  - **The per-part breakdown is not stored.** 01 has no column for it, and `grading_parts` is
    B6. Only the total goes to `marks_awarded`, with the `SELF_MARKED` flag.
  - **Once only:** the `UPDATE` is guarded by `is_correct IS NULL`. A second self-mark is 409
    `already_self_marked`, and an auto-scored answer is 409 `not_self_marked`. Another user's
    answer is 404.
  - **Idempotency-Key is required.** A replay returns the stored body with
    `Idempotent-Replay: true`.
  - **The route is user-tier write (`U` in the matrix).**
  - **Effects:**
    - the notebook entry is recomputed;
    - ANL rebuilds the (user, enrolment) from its facts, through the same path rescoring uses.
      The answer was `pending` there before.
    - GAM is untouched. A written answer earns attempt XP only, granted when it was saved.
    - No event is published: 07 names none for self-marking.
  - **Locking:** the answer's practice session row is locked first, as the answer transaction
    does, so a save in that session cannot interleave with the ANL rebuild.
    - A save in another session of the same learner can still race the rebuild. The
      rescoring job has the same window. The weekly rebuild audit (step 13) is the net.
- **v2 §5.5 worked example (`tests/modules/gam/test_v2_worked_example.py`).**
  - Friday's 06:00 settlement runs between the sync and the correction, because streaks
    settle lazily (step 6). Without it, `streak_state` would still read 6 on Saturday while
    the answer result showed 7.
  - The correction calls `apply_adjustments` directly at the rig's calendar date. The job's
    relay path is covered by `test_rescore_correction.py`.
- **§E test names that are covered under other names:**

  | 07 §E name | Where |
  |---|---|
  | `test_policy_rule_based` | `tests/modules/prac/test_policy.py` |
  | `test_compose_lesson`, `test_session_kinds` | `tests/modules/prac/test_sessions.py`, `test_routes.py` |
  | `test_settlement_vs_answer` | `tests/concurrency/test_late_answer_vs_settlement.py` (R5) |
  | `test_board_privacy` | `tests/modules/gam/test_boards.py` (field set, opted out) |
  | `test_authz_matrix_b3` | `tests/modules/auth/test_authz_matrix.py` (B1–B3 in one matrix) |
  | `test_previous_builds` | the B1 and B2 suites, run by the gate |
  | the 20 clock cases | `test_clock_cases.py` (12), `test_clock_cases_streak.py` (5), `test_session_rewards.py` (15), `test_boards.py` (2, board half), `test_rescore_correction.py` (17, 18) |

- **New §E tests:**
  - `tests/modules/gam/test_board_apply_lua.py`: a batch applied twice counts once; a
    consumer that dies after 3 of 9 board scripts is redelivered and completes only the other 6.
  - `tests/contract/test_events_b3.py`: `answer.recorded`, `session.completed` and
    `reward.granted` match committed v1 golden schemas. No field name matches a PII pattern
    (phone, email, name, guardian, birth, address, photo, token, IP, device id).
- **Critical coverage (F.1 #9):** the files 07 lists are added to
  `[tool.critical_coverage] paths`. Before this step the gate never checked them.
  - Five were under 95%: `levels` (float corrections), `rules` (no rules in force),
    `repair` (no loader, missing answer), `access` (Redis down, scope without id, the cache
    consumer) and `answer_save` (the insert lost to another session).
  - Each now has a direct test. None needed a code change.
- **Decisions files:** part 2 had grown to 752 lines. It is now parts 2–6, split at step
  boundaries with the text unchanged, so each file keeps to the 200-line rule. The gate does
  not check files at the repository root; these are kept to it by hand.
- **Contract coverage:** all B3 rows of 14 are served, except `POST /v1/admin/coupons` and
  `PATCH /v1/admin/coupons/{id}`. 14 marks them "3 (coupons 6)", so they are B6.
- **OpenAPI:** the snapshot is regenerated with the self-mark route.
- **Merged without the 1M replay (owner's decision, 2026-11-29).** 07 F.1 #3 asks for it before
  merge.
  - It ran locally at about 3,700 answers a minute, a projected 4.3 h. It was stopped at about
    184k of 960k stored answers, with no failure seen, and its database was dropped.
  - The owner chose to merge Builds 2 and 3 to `main` without it. It still has to run, nightly
    or on a CI large runner, and a failure is a Build 3 bug.
- **CI security job:** it had failed at set-up on `main` since Build 1. The cause was
  `aquasecurity/trivy-action@0.33.1`: the tag is `v0.33.1`, so pip-audit, gitleaks and trivy
  never ran.
  - It is now pinned to the commit of the verified `v0.36.0` tag (2026-04-22), not a mutable
    tag.
  - pip-audit run locally on the 120 pinned packages: no known vulnerabilities. gitleaks and
    trivy first run on CI after the merge.
