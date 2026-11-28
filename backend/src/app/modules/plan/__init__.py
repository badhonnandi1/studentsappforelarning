"""PLAN (notify): notifications, push and SMS. Public API of the module.

- ``send_sms`` (B1).
- ``notify`` and ``schedule_notify``: the inbox row and its push (B3, PLAN-02). AUTH registers
  the recipient loader (locale, minor) with ``set_recipient_loader`` at startup.
- ``get_usual_study_hours`` and ``users_with_study_hour``: the learned hour GAM's streak
  reminder uses. PRAC registers the answer hours (``set_answer_hours``), AUTH the enrolments
  the countdowns read (``set_enrolment_loader``).
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.plan.contracts.recipients import Recipient, RecipientLoader
from app.modules.plan.contracts.sources import AnswerHours, EnrolmentLoader, EnrolmentRef
from app.modules.plan.internal.repositories import study_hours as _hours
from app.modules.plan.internal.services.notify import notify, schedule_notify
from app.modules.plan.internal.services.recipients import set_recipient_loader
from app.modules.plan.internal.services.send import JOB_KIND, Purpose, send_sms
from app.modules.plan.internal.services.sources import set_answer_hours, set_enrolment_loader

CODE = "PLAN"
SCHEMA = "notify"

__all__ = [
    "CODE",
    "SCHEMA",
    "AnswerHours",
    "EnrolmentLoader",
    "EnrolmentRef",
    "Purpose",
    "Recipient",
    "RecipientLoader",
    "get_usual_study_hours",
    "job_handlers",
    "notify",
    "periodic_jobs",
    "routers",
    "schedule_notify",
    "send_sms",
    "set_answer_hours",
    "set_enrolment_loader",
    "set_recipient_loader",
    "users_with_study_hour",
]


async def get_usual_study_hours(
    session: AsyncSession, user_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, int]:
    """The learned Dhaka study hour (0–23) of those of ``user_ids`` that have one."""
    return await _hours.of(session, user_ids)


async def users_with_study_hour(
    session: AsyncSession, hour: int, after: uuid.UUID | None, limit: int
) -> list[uuid.UUID]:
    """Users whose usual study hour is ``hour``, in id order after ``after``."""
    return await _hours.at_hour(session, hour, after, limit)


def routers() -> list[Any]:
    from app.modules.plan.internal.routes import admin, countdowns, inbox

    return [inbox.router, countdowns.router, admin.router]


def job_handlers() -> dict[str, Any]:
    from app.modules.plan.internal.jobs import deliver, study_hour
    from app.modules.plan.internal.jobs.sms_send import handler
    from app.modules.plan.internal.services.notify import (
        DELIVER_KIND,
        SCHEDULED_KIND,
        run_scheduled,
    )

    return {JOB_KIND: handler, DELIVER_KIND: deliver.run, SCHEDULED_KIND: run_scheduled,
            study_hour.KIND: study_hour.handle}  # fmt: skip


def periodic_jobs() -> list[Any]:
    from app.modules.plan.internal.jobs import study_hour

    return [study_hour.PERIODIC]
