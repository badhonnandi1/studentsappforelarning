"""The staff template editor (07 §D.5; Staff ``plan.templates``). Writes are audited.

- A body uses ``{snake_case}`` placeholders only. SMS bodies stay within 2 segments (01 §3.4).
  An inbox body's first line is the title, so it must not be empty.
- ``PATCH`` replaces the body of one ``(code, lang, channel)``. It names the version it read
  (409 ``version_conflict`` otherwise) and may drop placeholders but not add any: senders pass
  a fixed set of parameters, and a new one would make every send of that template fail.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.security.actor import Actor
from app.modules import nfr, ops
from app.modules.plan.internal.models import Template
from app.modules.plan.internal.services import templates

BRACES = re.compile(r"\{[^{}]*\}")


def view(row: Template) -> dict[str, Any]:
    return {"code": row.code, "lang": row.lang, "channel": row.channel, "body": row.body,
            "version": row.version, "updated_at": row.updated_at.isoformat()}  # fmt: skip


def placeholders(body: str) -> set[str]:
    return set(templates.PLACEHOLDER.findall(body))


def check(channel: str, body: str) -> None:
    if any(not templates.PLACEHOLDER.fullmatch(b) for b in BRACES.findall(body)):
        raise ValidationAppError("Placeholders are {snake_case} names", code="invalid_placeholder")
    if channel == "sms" and templates.segments(body) > templates.MAX_TEMPLATE_SEGMENTS:
        raise ValidationAppError("SMS templates fit in 2 segments", code="template_too_long")
    if channel == "inbox" and not body.split("\n", 1)[0].strip():
        raise ValidationAppError("The first line of an inbox template is its title",
                                 code="template_title_missing")  # fmt: skip


def _target(code: str, lang: str, channel: str) -> ops.AuditTarget:
    return ops.AuditTarget(type="template", id=f"{code}:{lang}:{channel}")


async def create(
    session: AsyncSession, actor: Actor, values: dict[str, str], now: datetime, idem: nfr.Idem
) -> Any:
    check(values["channel"], values["body"])
    async with session.begin():
        target = _target(values["code"], values["lang"], values["channel"])
        async with ops.audited(session, actor, "plan.template.create", target, now=now) as audit:
            row = await session.scalar(insert(Template).values(**values, version=1, updated_at=now)
                                       .on_conflict_do_nothing().returning(Template))  # fmt: skip
            if row is None:
                raise ConflictError("This template exists; edit it instead", code="template_exists")
            audit.after = view(row)
        out = await idem.record(201, view(row), None)
    templates.clear_cache()
    return out


async def update(
    session: AsyncSession, actor: Actor, code: str, values: dict[str, Any], now: datetime,
    idem: nfr.Idem,
) -> Any:  # fmt: skip
    lang, channel, body = values["lang"], values["channel"], values["body"]
    check(channel, body)
    async with session.begin():
        row = await session.scalar(select(Template).where(
            Template.code == code, Template.lang == lang, Template.channel == channel)
            .with_for_update())  # fmt: skip
        if row is None:
            raise NotFoundError("No such template", code="template_not_found")
        if row.version != values["version"]:
            raise ConflictError("The template changed since you read it", code="version_conflict")
        if placeholders(body) - placeholders(row.body):
            raise ValidationAppError("A template cannot gain placeholders",
                                     code="placeholders_changed")  # fmt: skip
        target = _target(code, lang, channel)
        async with ops.audited(session, actor, "plan.template.update", target, before=view(row),
                               now=now) as audit:  # fmt: skip
            row.body, row.version, row.updated_at = body, row.version + 1, now
            audit.after = view(row)
        out = await idem.record(200, view(row), None)
    templates.clear_cache()
    return out
