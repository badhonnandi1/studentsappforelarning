"""The answer XP rule (v2 §5.1, 07 §E): a pure, table-driven check."""

from __future__ import annotations

from typing import Any

import pytest

from app.modules.gam.internal.engine.answer_rules import apply_cap, compute_answer_rewards
from app.modules.gam.internal.engine.rules import RuleSet
from tests.modules.gam.conftest import ctx

pytestmark = [pytest.mark.unit]

CASES: list[tuple[str, dict[str, Any], bool, list[tuple[str, int]], set[str]]] = [
    ("wrong: attempted only", {"is_correct": False}, False, [("answer_attempted", 2)], set()),
    ("correct: +2 +3", {}, False, [("answer_attempted", 2), ("answer_correct", 3)], set()),
    ("skipped", {"is_correct": None}, False, [("answer_attempted", 2)], set()),
    ("repeat within 24 h", {}, True, [], {"repeat_suppressed"}),
    ("cleared +5", {"notebook_transition": "cleared"}, False,
     [("answer_attempted", 2), ("answer_correct", 3), ("mistake_cleared", 5)], set()),
    ("cleared on a repeat still +5", {"notebook_transition": "cleared"}, True,
     [("mistake_cleared", 5)], {"repeat_suppressed"}),
    ("rapid guess flagged, awarded", {"time_spent_ms": 8_999}, False,
     [("answer_attempted", 2), ("answer_correct", 3)], {"rapid_guess"}),
    ("15% of 60 s is 9 s", {"time_spent_ms": 9_000}, False,
     [("answer_attempted", 2), ("answer_correct", 3)], set()),
    ("3 s minimum", {"time_estimate_s": 10, "time_spent_ms": 2_999}, False,
     [("answer_attempted", 2), ("answer_correct", 3)], {"rapid_guess"}),
    ("no estimate: 3 s", {"time_estimate_s": None, "time_spent_ms": 3_000}, False,
     [("answer_attempted", 2), ("answer_correct", 3)], set()),
    ("self-marked: attempt only", {"scoring_source": "self", "context": "written_self",
                                   "notebook_transition": "cleared"}, False,
     [("answer_attempted", 2)], set()),
    ("AI item: none", {"is_ai_item": True}, False, [], set()),
    ("exam answers: none here", {"context": "exam_live"}, False, [], set()),
]  # fmt: skip


@pytest.mark.parametrize(
    ("name", "over", "repeat", "want", "flags"), CASES, ids=[c[0] for c in CASES]
)
def test_answer_rules(rules: RuleSet, name: str, over: dict[str, Any], repeat: bool,
                      want: list[tuple[str, int]], flags: set[str]) -> None:  # fmt: skip
    del name
    intents, got_flags = compute_answer_rewards(ctx(**over), rules, repeat=repeat)
    assert [(i.reason_code, i.amount) for i in intents] == want
    assert all(i.capped for i in intents)
    assert got_flags == flags


def test_cap_splits_in_order(rules: RuleSet) -> None:
    intents, _ = compute_answer_rewards(ctx(notebook_transition="cleared"), rules, repeat=False)
    assert [i.amount for i in apply_cap(intents, 296, 300)] == [2, 2]
    assert apply_cap(intents, 300, 300) == []
    assert [i.amount for i in apply_cap(intents, 0, 300)] == [2, 3, 5]
