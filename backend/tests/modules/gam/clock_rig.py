"""A fixed-calendar harness for the clock cases (07 §E): November 2026 dates, answers through
the real answer transaction. Outbox partitions exist only from today, so outbox inserts are
captured in memory here; event payloads are checked in ``test_answer_transaction``."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules.nfr.contracts.events import EventEnvelope
from app.modules.nfr.internal.repositories import outbox
from app.modules.prac.contracts.answers import AnswerResult, SaveAnswerRequest
from app.modules.prac.internal.models import AttemptAnswer
from app.modules.prac.internal.schemas.sessions import StartSessionIn
from app.modules.prac.internal.services import answer_save, session_start
from tests.modules.gam.conftest import dhaka
from tests.modules.prac.conftest import Bank, actor_for, live

WED, THU, FRI, SAT = (date(2026, 11, d) for d in (25, 26, 27, 28))
MON, TUE = date(2026, 11, 30), date(2026, 12, 1)
WINDOW = timedelta(hours=6)


def evidence(device: datetime) -> dict[str, Any]:
    """Monotonic evidence that puts the answer at ``device``."""
    return {"last_server_sync": (device - timedelta(minutes=1)).isoformat(),
            "monotonic_since_sync_ms": 60_000}  # fmt: skip


@dataclass
class Rig:
    session: AsyncSession
    bank: Bank
    versions: list[uuid.UUID]
    events: list[EventEnvelope] = field(default_factory=list)

    async def open(self, *, user: uuid.UUID | None = None,
                   enrolment: uuid.UUID | None = None) -> uuid.UUID:  # fmt: skip
        body = StartSessionIn.model_validate({
            "client_session_id": str(uuid.uuid4()), "kind": "chapter",
            "enrolment_id": str(enrolment or self.bank.enrolment),
            "node_id": str(self.bank.free), "count": len(self.versions)})  # fmt: skip
        out = await session_start.start(self.session, actor_for(user or self.bank.student), body,
                                        dhaka(WED, 0, 0), lite=False)  # fmt: skip
        return uuid.UUID(str(out["session_id"]))

    async def send(
        self, sid: uuid.UUID, i: int, *, received: datetime, device: datetime | None = None,
        client: dict[str, Any] | None = None, wall: datetime | None = None,
        selected: str = "ga", time_ms: int = 20_000, user: uuid.UUID | None = None,
        answer_id: uuid.UUID | None = None, window: timedelta = WINDOW,
    ) -> AnswerResult:  # fmt: skip
        data = {"answer_id": str(answer_id or uuid7()), "lang": "bn",
                "question_version_id": str(self.versions[i]),
                "response": {"selected": [selected]}, "time_spent_ms": time_ms,
                "answered_at": (wall or device or received).isoformat(),
                "client": client if client is not None else (evidence(device) if device else None)}  # fmt: skip
        return await answer_save.save(self.session, actor_for(user or self.bank.student), sid,
                                      SaveAnswerRequest.model_validate(data), received,
                                      window=window)  # fmt: skip

    async def day(self, sid: uuid.UUID, on: date, n: int = 5, first: int = 0) -> list[AnswerResult]:
        """``n`` answers at receipt time from 20:00 on ``on``."""
        return [await self.send(sid, first + i, received=dhaka(on, 20, i)) for i in range(n)]

    async def stored(self, answer_id: uuid.UUID, user: uuid.UUID | None = None) -> AttemptAnswer:
        async with self.session.begin():
            stmt = select(AttemptAnswer).where(AttemptAnswer.user_id == (user or self.bank.student),
                                               AttemptAnswer.id == answer_id)  # fmt: skip
            return (await self.session.scalars(stmt)).one()


@pytest.fixture
async def rig(session: AsyncSession, bank: Bank, monkeypatch: pytest.MonkeyPatch) -> Rig:
    versions = [(await live(session, bank, time_estimate_s=60))[1] for _ in range(6)]
    made = Rig(session, bank, versions)

    async def capture(_: AsyncSession, envelope: EventEnvelope) -> None:
        made.events.append(envelope)

    monkeypatch.setattr(outbox, "insert_event", capture)
    return made
