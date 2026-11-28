"""PRAC's part of the weekly rebuild audit (07 §C.13), registered with ANL at startup: the
Mistake Notebook rebuilt from scratch (``notebook_fold``), then the GAM projections from the
answers' reward contexts. Read only."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import astuple
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import gam
from app.modules.prac.internal.models import AttemptAnswer
from app.modules.prac.internal.repositories import attempts, mistakes, rescoring
from app.modules.prac.internal.services import notebook_fold, reward_context
from app.modules.prac.internal.services.notebook_fold import FIELDS


async def notebook_differences(
    session: AsyncSession, user_id: uuid.UUID, rows: Sequence[AttemptAnswer]
) -> list[str]:
    """The entries rebuilt from scratch against the stored ones."""
    rebuilt = notebook_fold.fold(rows, await rescoring.latest_for_user(session, user_id)).entries
    stored = {e.question_id: e for e in await mistakes.for_user(session, user_id)}
    out = []
    for question in rebuilt.keys() | stored.keys():
        row, entry = stored.get(question), rebuilt.get(question)
        have = tuple(getattr(row, f) for f in FIELDS) if row is not None else None
        if (astuple(entry) if entry is not None else None) != have:
            out.append(f"notebook:{question}")
    return sorted(out)


async def check(
    session: AsyncSession, user_id: uuid.UUID, enrolment_id: uuid.UUID, now: datetime
) -> list[str]:
    """The notebook and GAM state are per user; the enrolment is ANL's concern."""
    del enrolment_id
    rows = await attempts.for_user(session, user_id)
    contexts = await reward_context.for_user(session, user_id)
    return await notebook_differences(session, user_id, rows) + await gam.audit_user(
        session, user_id, contexts, now)  # fmt: skip
