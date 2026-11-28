"""PLAN (notify): notifications, push and SMS. Public API of the module.

- ``send_sms`` (B1).
- ``notify`` and ``schedule_notify``: the inbox row and its push (B3, PLAN-02). AUTH registers
  the recipient loader (locale, minor) with ``set_recipient_loader`` at startup.
"""

from __future__ import annotations

from typing import Any

from app.modules.plan.contracts.recipients import Recipient, RecipientLoader
from app.modules.plan.internal.services.notify import notify, schedule_notify
from app.modules.plan.internal.services.recipients import set_recipient_loader
from app.modules.plan.internal.services.send import JOB_KIND, Purpose, send_sms

CODE = "PLAN"
SCHEMA = "notify"

__all__ = [
    "CODE",
    "SCHEMA",
    "Purpose",
    "Recipient",
    "RecipientLoader",
    "job_handlers",
    "notify",
    "routers",
    "schedule_notify",
    "send_sms",
    "set_recipient_loader",
]


def routers() -> list[Any]:
    from app.modules.plan.internal.routes import inbox

    return [inbox.router]


def job_handlers() -> dict[str, Any]:
    from app.modules.plan.internal.jobs import deliver
    from app.modules.plan.internal.jobs.sms_send import handler
    from app.modules.plan.internal.services.notify import (
        DELIVER_KIND,
        SCHEDULED_KIND,
        run_scheduled,
    )

    return {JOB_KIND: handler, DELIVER_KIND: deliver.run, SCHEDULED_KIND: run_scheduled}
