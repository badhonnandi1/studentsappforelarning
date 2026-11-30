"""**[Rule]** Streak counting and settlement (v2 §5.3, 07 §C.6.4): pure functions.

A day counts with at least 5 answers or 1 exam on its effective Dhaka date. Settlement, day by
day in date order, is the only place the length changes: counted +1; not counted with a freeze
held → frozen (one freeze used); otherwise missed → 0. Each settled length that is a multiple
of 7 grants a freeze, holding at most 2. A day with no run to protect (length 0) is ``idle``: no
freeze is spent and nothing is recorded.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Literal

from app.modules.gam.internal.engine.rules import StreakRules

Status = Literal["counted", "frozen", "missed", "idle"]


@dataclass
class Run:
    current_length: int
    longest: int
    started_on: date | None
    last_counted_date: date | None
    last_settled_date: date
    freezes_held: int


@dataclass(frozen=True)
class Settled:
    day: date
    status: Status
    granted: int | None = None  # the milestone length when a freeze was granted
    started_on: date | None = None  # the run the grant belongs to


def counts(answers: int, exams: int, rules: StreakRules) -> bool:
    return answers >= rules.min_answers or exams >= rules.min_exams


def settle_day(run: Run, day: date, counted: bool, rules: StreakRules) -> Settled:
    """Settle ``day`` (the day after ``last_settled_date``) and mutate ``run``."""
    run.last_settled_date = day
    if counted:
        run.current_length += 1
        run.started_on = run.started_on or day
        run.longest = max(run.longest, run.current_length)
        if (
            run.current_length % rules.freeze_every_days == 0
            and run.freezes_held < rules.max_freezes
        ):
            run.freezes_held += 1
            return Settled(day, "counted", run.current_length, run.started_on)
        return Settled(day, "counted")
    if run.current_length == 0:
        return Settled(day, "idle")
    if run.freezes_held > 0:
        run.freezes_held -= 1
        return Settled(day, "frozen")
    run.current_length, run.started_on = 0, None
    return Settled(day, "missed")


def settle_until(run: Run, before: date, counted: set[date], rules: StreakRules) -> list[Settled]:
    """Settle every day after ``last_settled_date`` and before ``before``, in order. Once the
    run is 0 and no counted day remains, the rest are idle and skipped in one step."""
    out: list[Settled] = []
    day = run.last_settled_date + timedelta(days=1)
    while day < before:
        if run.current_length == 0 and not any(day <= d < before for d in counted):
            run.last_settled_date = before - timedelta(days=1)
            break
        out.append(settle_day(run, day, day in counted, rules))
        day += timedelta(days=1)
    return out


def preview(run: Run, today: date, counted: set[date], rules: StreakRules) -> tuple[Run, bool]:
    """The run as it will read once every day before ``today`` is settled, without writing;
    and whether today already counts ("today counts" adds one to the shown length)."""
    ahead = replace(run)
    settle_until(ahead, today, counted, rules)
    return ahead, today in counted and today > run.last_settled_date
