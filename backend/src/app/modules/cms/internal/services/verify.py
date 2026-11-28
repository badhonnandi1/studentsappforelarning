"""Blind two-person key verification and the tie-break (06 §B.4, CMS-02; 01 §5.2 R7).

One transaction per verification, under ``FOR UPDATE`` on the question and version rows:

- The verifier holds an open ``verify`` or ``tiebreak`` assignment for the question, or claims
  a pooled one their ``content.verify`` grant covers. Otherwise 403.
- The author may not verify (403 here; the database CHECK rejects it too). A second entry by
  the same verifier is 409 ``already_verified``; a version not in review is 409.
- Auto-keyed types compare the entered key with the stored one (``qb.keys_equal``): a match
  sets ``verified``; a mismatch opens a ``tiebreak`` for a third person. The tie-break: equal
  to the author's key → ``verified``; equal to the first verifier's → back to ``draft`` with a
  note; neither → ``draft``.
- CQ, short and essay: the verifier confirms the model answers and rubric with
  ``{"confirm": true}``. Two confirmations from different people set ``verified``; after the
  first, the next ``verify`` assignment opens (result ``awaiting_confirmation``).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.core.security.actor import Actor
from app.modules import nfr, ops, qb
from app.modules.cms.internal.models import KeyVerification, ReviewAssignment
from app.modules.cms.internal.repositories import assignments as assignments_repo
from app.modules.cms.internal.repositories import workflow
from app.modules.cms.internal.schemas.workflow import VerifyIn
from app.modules.cms.internal.services import assign, transitions

CONFIRM = {"confirm": True}
CONFIRMATIONS = 2
REVIEW_KINDS = ("verify", "tiebreak")


def _entered(state: qb.VersionState, raw: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """The stored form of the entered key and whether it matches the author's."""
    loc = ["body", "entered_key"]
    if state.type in qb.WRITTEN_TYPES:
        if raw != CONFIRM:
            raise ValidationAppError("Confirm the model answers and rubric with {confirm: true}",
                                     details={"fields": [{"loc": loc, "msg": "confirm"}]})  # fmt: skip
        return dict(CONFIRM), True
    try:
        entered = qb.parse_key(state.type, raw).model_dump(mode="json")
    except (ValidationError, ValueError) as exc:
        raise ValidationAppError("The entered key is not valid for this question type",
                                 details={"fields": [{"loc": loc, "msg": str(exc)[:300]}]}) from exc  # fmt: skip
    return entered, qb.keys_equal(state.type, state.answer_key, entered)


async def _assignment(
    session: AsyncSession, actor: Actor, state: qb.VersionState
) -> ReviewAssignment:
    open_rows = await assignments_repo.open_for(session, state.question_id, REVIEW_KINDS, lock=True)
    mine = [a for a in open_rows if a.assignee_id == actor.user_id]
    pooled = [a for a in open_rows if a.assignee_id is None]
    if not mine and not pooled:
        raise ForbiddenError("You have no open verification assignment for this question",
                             code="no_assignment")  # fmt: skip
    row = (mine or pooled)[0]
    row.assignee_id = actor.user_id
    return row


async def _move(
    session: AsyncSession, actor: Actor, state: qb.VersionState, to: str, now: datetime,
    note: str | None,
) -> None:  # fmt: skip
    await qb.set_status(session, state.id, to, now=now)
    await workflow.add_event(session, state.question_id, state.id, ("in_review", to),
                             actor.user_id, now=now, note=note)  # fmt: skip
    left = await assignments_repo.open_for(session, state.question_id, REVIEW_KINDS)
    await assignments_repo.finish(session, [a.id for a in left], "cancelled", now=now)


async def _decide(
    session: AsyncSession, actor: Actor, state: qb.VersionState, role: str,
    entered: dict[str, Any], matches: bool, earlier: list[KeyVerification], now: datetime,
) -> str:  # fmt: skip
    people = {state.authored_by, actor.user_id, *(v.verifier_id for v in earlier)}

    async def next_assignment(kind: str) -> None:
        await assign.create(session, question_id=state.question_id, kind=kind,
                            node_id=state.primary_node_id, now=now, exclude=people,
                            tenant_id=state.tenant_id)  # fmt: skip

    if state.type in qb.WRITTEN_TYPES:
        if 1 + sum(v.matches for v in earlier) < CONFIRMATIONS:
            await next_assignment("verify")
            return "awaiting_confirmation"
        await _move(session, actor, state, "verified", now, None)
        return "verified"
    if matches:
        await _move(session, actor, state, "verified", now, None)
        return "verified"
    if role == "verifier":
        await next_assignment("tiebreak")
        return "tiebreak_required"
    first = next((v for v in earlier if v.role == "verifier"), None)
    agrees = first is not None and qb.keys_equal(state.type, first.entered_key, entered)
    note = ("The tie-break agreed with the verifier, not the author" if agrees
            else "The tie-break matched neither the author nor the verifier")  # fmt: skip
    await _move(session, actor, state, "draft", now, note)
    return "returned_to_draft"


async def verify(
    session: AsyncSession, actor: Actor, version_id: uuid.UUID, body: VerifyIn,
    now: datetime, idem: nfr.Idem,
) -> Any:  # fmt: skip
    async with session.begin():
        state = await qb.version_state(session, version_id, lock=True)
        if state is None:
            raise NotFoundError("Question version not found")
        if actor.user_id == state.authored_by:
            raise ForbiddenError("You cannot verify your own version", code="own_version")
        await transitions.check(session, actor, state.status, "verified", state.primary_node_id)
        earlier = await workflow.verifications_of(session, version_id)
        if any(v.verifier_id == actor.user_id for v in earlier):
            raise ConflictError("You have already verified this version", code="already_verified")
        assignment = await _assignment(session, actor, state)
        role = "tiebreak" if assignment.kind == "tiebreak" else "verifier"
        entered, matches = _entered(state, body.entered_key)
        await workflow.add_verification(session, version_id, state.authored_by, actor.user_id,
                                        role=role, entered_key=entered, matches=matches, now=now)  # fmt: skip
        await assignments_repo.finish(session, [assignment.id], "done", now=now)
        result = await _decide(session, actor, state, role, entered, matches, earlier, now)
        out = {"result": result, "matches": matches}
        async with ops.audited(session, actor, "cms.verification.create",
                               ops.AuditTarget(type="question_version", id=str(version_id)),
                               now=now) as audit:  # fmt: skip
            audit.after = {**out, "role": role, "note": body.note}
        return await idem.record(200, out, None)
