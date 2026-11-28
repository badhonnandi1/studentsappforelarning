"""The guards around the rule versions and the reward-repair job: no rules in force, an unknown
version, a repair before PRAC registered its loader, and a repair for an answer that is gone."""

from __future__ import annotations

import time
import uuid
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules.gam.internal.engine import rules
from app.modules.gam.internal.services import repair
from app.modules.nfr.contracts.jobs import JobContext
from tests.modules.gam.conftest import NOON

pytestmark = [pytest.mark.unit]
NO_DB: Any = None  # nothing below reaches the session


async def test_no_rules_in_force_and_an_unknown_version(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rules, "_cache", (time.monotonic(), []))
    with pytest.raises(LookupError, match="no reward rules in force"):
        await rules.rules_for(NO_DB, NOON)
    with pytest.raises(LookupError, match="version 9 not found"):
        await rules.rules_version(NO_DB, 9)


def _ctx() -> JobContext:
    return JobContext(uuid7(), repair.KIND, "gam", 1, NO_DB, NOON)


async def test_a_repair_needs_the_loader_and_skips_a_missing_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = {"user_id": str(uuid7()), "answer_id": str(uuid7())}
    monkeypatch.setattr(repair, "_LOADER", [])
    with pytest.raises(RuntimeError, match="no answer loader"):
        await repair.handle(_ctx(), payload)
    seen: list[uuid.UUID] = []

    async def gone(_: AsyncSession, user: uuid.UUID, answer: uuid.UUID, now: Any) -> None:
        seen.append(answer)

    repair.register_answer_loader(gone)
    await repair.handle(_ctx(), payload)  # logs and returns: nothing to award
    assert seen == [uuid.UUID(payload["answer_id"])]
