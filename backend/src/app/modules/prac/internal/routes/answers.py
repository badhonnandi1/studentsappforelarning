"""Practice answers (07 §C.4, §D.1, 14 §3).

- ``POST /v1/practice/sessions/{id}/answers``: T-answer. ``answer_id`` is the idempotency key
  (an ``Idempotency-Key`` header, when sent, must match it): 201 for a new answer, 200 with
  ``duplicate: true`` for a replay. Learn mode returns the score, key and explanation; Test
  mode returns only the receipt.
- ``POST /v1/practice/answers:sync``: T-answer. Up to 50 offline answers, each saved on its
  own; per-answer ``stored``, ``duplicate`` or ``rejected`` (with the error code). Self-mark
  joins in step 10.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.errors import ValidationAppError
from app.core.security.actor import Actor
from app.core.security.deps import user_tier
from app.core.settings import get_settings
from app.modules.prac.contracts.answers import AnswerResult, SaveAnswerRequest
from app.modules.prac.internal.schemas.answers import SyncIn, SyncOut
from app.modules.prac.internal.services import answer_save, answer_sync

router = APIRouter(prefix="/v1/practice", tags=["practice"])
Session = Annotated[AsyncSession, Depends(get_session)]
Now = Annotated[Clock, Depends(get_clock)]
Answerer = Annotated[Actor, Depends(user_tier("answer"))]


@router.post("/sessions/{session_id}/answers", status_code=201, response_model=AnswerResult,
             responses={200: {"model": AnswerResult, "description": "A replay"}})  # fmt: skip
async def save_answer(
    session_id: uuid.UUID,
    body: SaveAnswerRequest,
    actor: Answerer,
    session: Session,
    clock: Now,
    idempotency_key: Annotated[uuid.UUID | None, Header()] = None,
) -> JSONResponse:
    if idempotency_key is not None and idempotency_key != body.answer_id:
        raise ValidationAppError(
            "Idempotency-Key must equal answer_id", code="idempotency_mismatch"
        )
    window = timedelta(hours=get_settings().prac_effective_window_h)
    result = await answer_save.save(session, actor, session_id, body, clock.now(), window=window)
    content = result.model_dump(mode="json", exclude_unset=True)
    return JSONResponse(content, 200 if result.duplicate else 201)


@router.post("/answers:sync", response_model=SyncOut, response_model_exclude_unset=True)
async def sync_answers(body: SyncIn, actor: Answerer, session: Session, clock: Now) -> SyncOut:
    window = timedelta(hours=get_settings().prac_effective_window_h)
    items = await answer_sync.sync(session, actor, body.answers, clock.now(), window=window)
    return SyncOut(results=items)
