"""The replay stream (07 §C.13), generated from a seed, without I/O.

Each learner works through sessions of ``questions`` items from Friday evening Dhaka, so the
stream crosses midnight and the Saturday week boundary. One session in five is offline: its
answers carry monotonic clock evidence and reach the server together, up to 5 h 50 min after
they were given (inside the 6 h window), which reorders them against everyone else's. One
answer in twenty is sent again later with the same id (a retry). Some learners skip a day.
"""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from app.core.ids import uuid7
from app.shared.dhaka_date import DHAKA

DUPLICATE_RATE = 0.05
OFFLINE_RATE = 0.2
RAPID_RATE = 0.03
MAX_DELAY = timedelta(hours=5, minutes=50)


@dataclass(frozen=True)
class Start:
    at: datetime
    learner: int
    session: int


@dataclass(frozen=True)
class Send:
    at: datetime  # received by the server
    learner: int
    session: int
    item: int
    answer_id: uuid.UUID
    selected: str | None  # "ga" is the key, "ka" is wrong, None is a skip
    device_at: datetime
    synced_at: datetime  # the device's last server sync (the session start)
    time_spent_ms: int
    duplicate: bool


Event = Start | Send


def friday_evening(on_or_after: date) -> datetime:
    days = (4 - on_or_after.weekday()) % 7
    return datetime.combine(on_or_after + timedelta(days=days), time(20), DHAKA)


def _pick(rng: random.Random, skill: float) -> str | None:
    roll = rng.random()
    return "ga" if roll < skill else None if roll > 0.97 else "ka"


def _session(
    rng: random.Random, learner: int, number: int, start: datetime, size: int, skill: float
) -> tuple[list[Event], datetime]:
    out: list[Event] = [Start(start, learner, number)]
    offline = rng.random() < OFFLINE_RATE
    device = start + timedelta(seconds=rng.randint(5, 30))
    given = []
    for item in range(size):
        spent = rng.randint(800, 1500) if rng.random() < RAPID_RATE else rng.randint(4000, 90000)
        device += timedelta(milliseconds=spent + rng.randint(500, 3000))
        given.append((item, device, spent))
    sync = given[0][1] + timedelta(seconds=rng.randint(60, int(MAX_DELAY.total_seconds())))
    sync = max(sync, device + timedelta(seconds=1))
    for item, at, spent in given:
        received = sync if offline else at + timedelta(milliseconds=rng.randint(200, 3000))
        send = Send(received, learner, number, item, uuid7(), _pick(rng, skill), at, start,
                    spent, duplicate=False)  # fmt: skip
        out.append(send)
        if rng.random() < DUPLICATE_RATE:
            again = received + timedelta(seconds=rng.randint(1, 7200))
            out.append(Send(again, learner, number, item, send.answer_id, send.selected, at,
                            start, spent, duplicate=True))  # fmt: skip
    return out, max(device, sync if offline else device)


def learner_events(
    learner: int, per_learner: int, questions: int, seed: int, first: datetime
) -> list[Event]:
    """One learner's sessions in the order the server sees them. Learners are independent
    (their own seed), so they can be generated and played one at a time and in parallel."""
    if per_learner % questions:
        raise ValueError("per_learner must be a multiple of questions")
    rng = random.Random(f"{seed}:{learner}")
    skill = rng.uniform(0.45, 0.9)
    at = first + timedelta(minutes=rng.randint(0, 180))
    sessions = per_learner // questions
    rest = rng.randrange(sessions) if rng.random() < 0.3 else -1
    events: list[Event] = []
    for number in range(sessions):
        batch, end = _session(rng, learner, number, at, questions, skill)
        events += batch
        at = end + (timedelta(hours=30) if number == rest
                    else timedelta(minutes=rng.randint(5, 90)))  # fmt: skip
    order = {Start: 0, Send: 1}
    return sorted(events, key=lambda e: (e.at, order[type(e)]))
