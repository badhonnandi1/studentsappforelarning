"""Concept notes (06 §D.2, QB-04): linked from versions, rendered by the render job (step 5).
Notes are edited in place (they are not versioned like questions). Every write is audited."""

from __future__ import annotations

import unicodedata
import uuid
from datetime import datetime
from typing import Any

from pydantic_core import to_jsonable_python
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules import nfr, ops, tax
from app.modules.qb.internal.models import ConceptNote
from app.modules.qb.internal.repositories import papers as repo
from app.modules.qb.internal.schemas.papers import NoteIn, NotePatch
from app.modules.qb.internal.services.render_requests import request_note_render

COLUMNS = ("id", "node_id", "kind", "title_bn", "title_en", "body", "rendered_html", "status")
TEXT = ("title_bn", "title_en", "body")
NEXT = {
    "draft": {"in_review", "published"},
    "in_review": {"draft", "published"},
    "published": {"draft", "retired"},
    "retired": {"draft"},
}


def note_out(note: ConceptNote) -> dict[str, Any]:
    return dict(to_jsonable_python({c: getattr(note, c) for c in COLUMNS}))


async def _check_node(session: AsyncSession, node_id: uuid.UUID) -> None:
    if await tax.get_node(session, node_id) is None:
        raise NotFoundError("Taxonomy node not found", details={"node_ids": [str(node_id)]})


def _target(note_id: uuid.UUID) -> ops.AuditTarget:
    return ops.AuditTarget(type="concept_note", id=str(note_id))


async def create_note(
    session: AsyncSession, actor: Actor, body: NoteIn, now: datetime, idem: nfr.Idem
) -> Any:
    async with session.begin():
        await _check_node(session, body.node_id)
        values = body.model_dump()
        for name in TEXT:
            if values[name] is not None:
                values[name] = unicodedata.normalize("NFC", values[name])
        note = ConceptNote(id=uuid7(), status="draft", created_by=actor.user_id, **values)
        session.add(note)
        await session.flush()
        await request_note_render(session, note, now=now)
        async with ops.audited(session, actor, "qb.concept_note.create", _target(note.id),
                               now=now) as audit:  # fmt: skip
            audit.after = note_out(note)
        return await idem.record(201, note_out(note), note.id)


async def update_note(
    session: AsyncSession, actor: Actor, note_id: uuid.UUID, patch: NotePatch, now: datetime
) -> dict[str, Any]:
    """A text change clears ``rendered_html`` and asks the render job to draw it again."""
    async with session.begin():
        note = await repo.get_note(session, note_id, lock=True)
        if note is None:
            raise NotFoundError("Concept note not found")
        before = note_out(note)
        given = patch.model_fields_set
        if patch.node_id is not None:
            await _check_node(session, patch.node_id)
            note.node_id = patch.node_id
        for name in TEXT:
            value = getattr(patch, name)
            if name in given and (value is not None or name == "title_en"):
                setattr(note, name, None if value is None else unicodedata.normalize("NFC", value))
                note.rendered_html = None
        if patch.status is not None and patch.status != note.status:
            if patch.status not in NEXT[note.status]:
                raise ConflictError(f"A {note.status} note cannot become {patch.status}",
                                    code="invalid_transition")  # fmt: skip
            note.status = patch.status
        note.updated_at = now
        await session.flush()
        if note.rendered_html is None:
            await request_note_render(session, note, now=now)
        async with ops.audited(session, actor, "qb.concept_note.update", _target(note.id),
                               now=now) as audit:  # fmt: skip
            audit.before, audit.after = before, note_out(note)
        return note_out(note)
