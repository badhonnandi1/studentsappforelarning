"""The B3 events (07 §E): ``answer.recorded``, ``session.completed`` and ``reward.granted`` match
their committed v1 schemas and carry no PII. The payloads as the answer transaction writes them
are validated in ``tests/modules/prac/test_answer_transaction.py``; a schema change consumers
would see must be deliberate (see ``test_event_envelope``; refresh with ``UPDATE_GOLDEN=1``)."""

from __future__ import annotations

import re
from typing import Any

import pytest
from pydantic import BaseModel

from app.modules.gam.contracts.events import RewardGranted
from app.modules.prac.contracts.events import AnswerRecorded, SessionCompleted
from tests.contract.test_event_envelope import matches_golden

pytestmark = [pytest.mark.contract]
EVENTS: dict[str, type[BaseModel]] = {"answer_recorded_v1": AnswerRecorded,
                                      "session_completed_v1": SessionCompleted,
                                      "reward_granted_v1": RewardGranted}  # fmt: skip
PII = re.compile(r"phone|email|name|guardian|birth|dob|address|photo|token|ip_|device_id")


def _fields(schema: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    for part in (schema, *schema.get("$defs", {}).values()):
        found |= set(part.get("properties", {}))
    return found


@pytest.mark.parametrize("name", sorted(EVENTS))
def test_schema_matches_golden(name: str) -> None:
    matches_golden(name, EVENTS[name])


@pytest.mark.parametrize("name", sorted(EVENTS))
def test_no_personal_data(name: str) -> None:
    fields = _fields(EVENTS[name].model_json_schema())
    assert fields
    assert sorted(f for f in fields if PII.search(f)) == []
