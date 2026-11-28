"""Previous-year papers (06 §D.2, QB-09). A paper pins published versions, so it reads the same
forever. Items and tracks change only while the paper is a draft; publishing needs an item.
Every write is audited.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic_core import to_jsonable_python
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules import nfr, ops, tax
from app.modules.qb.internal.models import Paper, PaperItem
from app.modules.qb.internal.repositories import papers as repo
from app.modules.qb.internal.repositories import versions_read
from app.modules.qb.internal.schemas.papers import ItemIn, PaperIn, PaperPatch

META = ("unit", "exam_name", "title_bn", "title_en", "total_marks", "duration_min")
COLUMNS = ("id", "kind", "board_code", "year", *META, "status", "tenant_id")
NEXT = {"draft": {"published"}, "published": {"retired"}, "retired": set[str]()}


def _invalid(loc: list[object], msg: str) -> ValidationAppError:
    return ValidationAppError(msg, details={"fields": [{"loc": loc, "msg": msg}]})


async def _check_items(session: AsyncSession, items: list[ItemIn]) -> None:
    found = {v.id: v.status for v, _ in await versions_read.versions(
        session, [i.question_version_id for i in items]
    )}  # fmt: skip
    for n, item in enumerate(items):
        if found.get(item.question_version_id) != "published":
            raise _invalid(["body", "items", n, "question_version_id"],
                           "Paper items must be published question versions")  # fmt: skip


async def _check_tracks(session: AsyncSession, track_ids: list[uuid.UUID]) -> None:
    for n, track_id in enumerate(track_ids):
        if await tax.get_track(session, track_id) is None:
            raise _invalid(["body", "track_ids", n], "Unknown track")


def _items(paper_id: uuid.UUID, items: list[ItemIn]) -> list[PaperItem]:
    return [PaperItem(paper_id=paper_id, **i.model_dump()) for i in items]


async def paper_out(session: AsyncSession, paper: Paper) -> dict[str, Any]:
    out = {c: getattr(paper, c) for c in COLUMNS}
    out["track_ids"] = await repo.tracks_of(session, paper.id)
    out["items"] = [
        {"position": i.position, "question_version_id": i.question_version_id,
         "section_label": i.section_label}
        for i in await repo.items_of(session, paper.id)
    ]  # fmt: skip
    return dict(to_jsonable_python(out))


async def create_paper(
    session: AsyncSession, actor: Actor, body: PaperIn, now: datetime, idem: nfr.Idem
) -> Any:
    async with session.begin():
        if body.board_code is not None and not await tax.board_exists(session, body.board_code):
            raise _invalid(["body", "board_code"], "Unknown board")
        await _check_tracks(session, body.track_ids)
        await _check_items(session, body.items)
        paper = Paper(id=uuid7(), status="draft",
                      **body.model_dump(exclude={"track_ids", "items"}))  # fmt: skip
        session.add(paper)
        await session.flush()
        await repo.replace_items(session, paper.id, _items(paper.id, body.items))
        await repo.replace_tracks(session, paper.id, body.track_ids)
        await session.flush()
        out = await paper_out(session, paper)
        async with ops.audited(
            session,
            actor,
            "qb.paper.create",
            ops.AuditTarget(type="paper", id=str(paper.id)),
            now=now,
        ) as audit:
            audit.after = out  # fmt: skip
        return await idem.record(201, out, paper.id)


async def update_paper(
    session: AsyncSession, actor: Actor, paper_id: uuid.UUID, patch: PaperPatch, now: datetime
) -> dict[str, Any]:
    async with session.begin():
        paper = await repo.get(session, paper_id, lock=True)
        if paper is None:
            raise NotFoundError("Paper not found")
        given = patch.model_fields_set
        before = await paper_out(session, paper)
        if given & {"items", "track_ids"} and paper.status != "draft":
            raise ConflictError("Items and tracks change only while the paper is a draft",
                                code="paper_not_draft")  # fmt: skip
        if patch.items is not None:
            await _check_items(session, patch.items)
            await repo.replace_items(session, paper.id, _items(paper.id, patch.items))
        if patch.track_ids is not None:
            await _check_tracks(session, patch.track_ids)
            await repo.replace_tracks(session, paper.id, patch.track_ids)
        for name in META:
            if name in given and getattr(patch, name) is not None:
                setattr(paper, name, getattr(patch, name))
        await session.flush()
        if patch.status is not None and patch.status != paper.status:
            if patch.status not in NEXT[paper.status]:
                raise ConflictError(f"A {paper.status} paper cannot become {patch.status}",
                                    code="invalid_transition")  # fmt: skip
            if patch.status == "published" and not await repo.items_of(session, paper.id):
                raise _invalid(["body", "status"], "A paper needs items before it is published")
            paper.status = patch.status
        await session.flush()
        out = await paper_out(session, paper)
        async with ops.audited(
            session,
            actor,
            "qb.paper.update",
            ops.AuditTarget(type="paper", id=str(paper.id)),
            now=now,
        ) as audit:
            audit.before, audit.after = before, out  # fmt: skip
        return out
