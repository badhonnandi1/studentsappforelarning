"""The question workflow under ``/v1/admin`` (06 §D.2, 14 §3.5): Staff, SSO with MFA.

Each route needs its permission in some scope; the service checks that the scope covers the
question's primary node. Routes marked R in 06 need an ``Idempotency-Key``.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.security.actor import Actor
from app.core.security.deps import staff_permission
from app.modules import nfr, qb
from app.modules.cms.internal.schemas.workflow import (
    DraftIn,
    NewVersionIn,
    PreviewIn,
    RetireIn,
    SubmitIn,
    VerifyIn,
)
from app.modules.cms.internal.services import drafts, publish, questions, verify

router = APIRouter(prefix="/v1/admin", tags=["admin"])
Reader = Annotated[Actor, Depends(staff_permission("content.read", any_scope=True))]
Author = Annotated[Actor, Depends(staff_permission("content.author", any_scope=True))]
Verifier = Annotated[Actor, Depends(staff_permission("content.verify", any_scope=True))]
Publisher = Annotated[Actor, Depends(staff_permission("content.publish", any_scope=True))]
Session = Annotated[AsyncSession, Depends(get_session)]
Now = Annotated[Clock, Depends(get_clock)]


async def _author(actor: Author) -> uuid.UUID:
    return actor.user_id


async def _verifier(actor: Verifier) -> uuid.UUID:
    return actor.user_id


async def _publisher(actor: Publisher) -> uuid.UUID:
    return actor.user_id


CreateIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("cms.question.create", user=_author))]
VersionIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("cms.question.version", user=_author))]
SubmitIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("cms.question.submit", user=_author))]
VerifyIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("cms.verification", user=_verifier))]
PublishIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("cms.question.publish",
                                                         user=_publisher))]  # fmt: skip
RetireIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("cms.question.retire", user=_publisher))]


@router.post("/questions", status_code=201)
async def create_question(
    body: qb.QuestionIn, actor: Author, session: Session, clock: Now, idem: CreateIdem
) -> Response:
    if idem.replay is not None:
        return idem.replay
    return JSONResponse(await questions.create(session, actor, body, clock.now(), idem), 201)


@router.get("/questions/{question_id}")
async def get_question(question_id: uuid.UUID, actor: Reader, session: Session) -> dict[str, Any]:
    return await questions.detail(session, actor, question_id)


@router.put("/questions/{question_id}/draft")
async def save_draft(
    question_id: uuid.UUID, body: DraftIn, actor: Author, session: Session, clock: Now
) -> dict[str, Any]:
    return await drafts.save(session, actor, question_id, body, clock.now())


@router.post("/questions/{question_id}/versions", status_code=201)
async def create_version(
    question_id: uuid.UUID, body: NewVersionIn, actor: Author, session: Session, clock: Now,
    idem: VersionIdem,
) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    made = await questions.new_version(session, actor, question_id, body.payload, clock.now(),
                                       idem)  # fmt: skip
    return JSONResponse(made, 201)


@router.post("/questions/{question_id}:preview")
async def preview(
    question_id: uuid.UUID, body: PreviewIn, actor: Reader, session: Session
) -> dict[str, Any]:
    return await questions.preview(session, actor, question_id, body)


@router.post("/questions/{question_id}:submit-review")
async def submit_review(
    question_id: uuid.UUID, body: SubmitIn, actor: Author, session: Session, clock: Now,
    idem: SubmitIdem,
) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    return JSONResponse(await publish.submit(session, actor, question_id, body, clock.now(), idem))


@router.post("/question-versions/{version_id}/verifications")
async def create_verification(
    version_id: uuid.UUID, body: VerifyIn, actor: Verifier, session: Session, clock: Now,
    idem: VerifyIdem,
) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    return JSONResponse(await verify.verify(session, actor, version_id, body, clock.now(), idem))


@router.post("/question-versions/{version_id}:publish")
async def publish_version(
    version_id: uuid.UUID, actor: Publisher, session: Session, clock: Now, idem: PublishIdem
) -> Response:
    if idem.replay is not None:
        return idem.replay
    return JSONResponse(await publish.publish(session, actor, version_id, clock.now(), idem))


@router.post("/question-versions/{version_id}:retire")
async def retire_version(
    version_id: uuid.UUID, body: RetireIn, actor: Publisher, session: Session, clock: Now,
    idem: RetireIdem,
) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    out = await publish.retire(session, actor, version_id, body.reason, clock.now(), idem)
    return JSONResponse(out)
