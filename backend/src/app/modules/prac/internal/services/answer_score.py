"""Check and score one answer against its session item (07 §C.4 steps 2–3).

Pure apart from the version read: the caller holds the session row lock. A written item
(``cq``, ``short``, ``essay``) is stored unscored for its one self-mark (step 10).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.modules import qb
from app.modules.prac.contracts.answers import SaveAnswerRequest
from app.modules.prac.internal.models import PracticeSession, SessionItem
from app.modules.prac.internal.models.attempt import LATE_SYNC, RAPID_GUESS, RETIRED_VERSION
from app.modules.prac.internal.repositories import attempts
from app.modules.prac.internal.repositories import sessions as repo
from app.modules.prac.internal.services.effective_time import Effective

LIMIT_GRACE = timedelta(seconds=30)  # network and clock slack on a timed test
RAPID_FLOOR_MS = 3_000
RAPID_SHARE = Decimal("0.15")


@dataclass(frozen=True)
class Scored:
    item: SessionItem
    version: qb.QuestionVersionDTO
    score: qb.Score
    context: str
    scoring_source: str
    flags: int


async def _item(
    session: AsyncSession, row: PracticeSession, body: SaveAnswerRequest
) -> SessionItem:
    if row.status != "open":
        raise ConflictError("The session is not open", code="session_not_open")
    item = await repo.item_for(session, row.id, body.question_version_id)
    if item is None:
        raise NotFoundError("The question is not in this session", code="item_not_in_session")
    if await attempts.answered_in_session(session, row.user_id, row.id, body.question_version_id):
        raise ConflictError("This question is already answered", code="item_already_answered")
    return item


def _within_limit(row: PracticeSession, effective: Effective) -> None:
    if row.time_limit_s is None:
        return
    if effective.at > row.started_at + timedelta(seconds=row.time_limit_s) + LIMIT_GRACE:
        raise ConflictError("The session time limit has passed", code="time_limit_passed")


def _flags(version: qb.QuestionVersionDTO, body: SaveAnswerRequest, effective: Effective) -> int:
    rapid = max(RAPID_FLOOR_MS, int(RAPID_SHARE * version.time_estimate_s * 1000))
    return ((RAPID_GUESS if body.time_spent_ms < rapid else 0)
            | (LATE_SYNC if effective.late else 0)
            | (RETIRED_VERSION if version.status != "published" else 0))  # fmt: skip


async def check_and_score(
    session: AsyncSession, row: PracticeSession, body: SaveAnswerRequest, effective: Effective
) -> Scored:
    item = await _item(session, row, body)
    _within_limit(row, effective)
    found = await qb.get_versions(session, [body.question_version_id], include_key=True)
    if not found or found[0].answer_key is None:
        raise NotFoundError("The question is not in this session", code="item_not_in_session")
    version = found[0]
    if body.lang not in {c.lang for c in version.content}:
        raise ValidationAppError("The question has no content in this language",
                                 code="lang_unavailable")  # fmt: skip
    try:
        response = qb.parse_response(version.type, body.response)
    except ValidationError as err:
        raise ValidationAppError("The response does not fit the question type",
                                 code="invalid_response") from err  # fmt: skip
    score = qb.score_response(version.type, version.answer_key, response, version.marks,
                              row.negative_marking)  # fmt: skip
    written = score.outcome == "manual"
    context = "written_self" if written else f"practice_{row.mode}"
    return Scored(item, version, score, context, "self" if written else "auto",
                  _flags(version, body, effective))  # fmt: skip


def explanation(version: qb.QuestionVersionDTO, lang: str) -> str | None:
    for content in version.content:
        if content.lang == lang:
            return content.rendered_explanation
    return None


def marks_of(score: qb.Score) -> Decimal:
    return score.marks_awarded if score.marks_awarded is not None else Decimal(0)
