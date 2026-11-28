"""Streak settlement as a pure rule (v2 §5.3, 07 §C.6.4)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.modules.gam.internal.engine.rules import RuleSet
from app.modules.gam.internal.engine.streak_rules import Run, preview, settle_until
from tests.modules.gam.conftest import DAY, days

pytestmark = [pytest.mark.unit]


def fresh() -> Run:
    return Run(0, 0, None, None, DAY - timedelta(days=1), 0)


def test_milestones_grant_at_most_two(rules: RuleSet) -> None:
    run = fresh()
    out = settle_until(run, DAY + timedelta(days=21), set(days(21)), rules.streak)
    assert [s.granted for s in out if s.granted] == [7, 14]
    assert (run.current_length, run.freezes_held, run.started_on) == (21, 2, DAY)


def test_freeze_then_reset_then_restart(rules: RuleSet) -> None:
    run = fresh()
    counted = set(days(7)) | {DAY + timedelta(days=10)}
    out = settle_until(run, DAY + timedelta(days=11), counted, rules.streak)
    assert [s.status for s in out[7:]] == ["frozen", "missed", "idle", "counted"]
    assert (run.current_length, run.longest, run.freezes_held) == (1, 7, 0)
    assert run.started_on == DAY + timedelta(days=10)


def test_long_idle_gap_is_one_step(rules: RuleSet) -> None:
    run = fresh()
    assert settle_until(run, DAY + timedelta(days=400), set(), rules.streak) == []
    assert run.last_settled_date == DAY + timedelta(days=399)


def test_preview_counts_today_without_writing(rules: RuleSet) -> None:
    run = fresh()
    settle_until(run, DAY + timedelta(days=6), set(days(6)), rules.streak)
    ahead, today = preview(run, DAY + timedelta(days=6), {DAY + timedelta(days=6)}, rules.streak)
    assert (ahead.current_length, today, run.current_length) == (6, True, 6)
