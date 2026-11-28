"""``qb.preview`` (06 §D.2 ``:preview``) and concept-note rendering through the render event."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.errors import NotFoundError, UnavailableError, ValidationAppError
from app.core.security.actor import Actor
from app.core.settings import get_settings
from app.modules import qb
from app.modules.nfr.internal.models import OutboxEvent
from app.modules.qb.contracts.authoring import VersionIn
from app.modules.qb.internal.models import ConceptNote
from app.modules.qb.internal.render import render_job
from app.modules.qb.internal.schemas.papers import NoteIn, NotePatch
from app.modules.qb.internal.services import notes
from tests.modules.qb.conftest import MCQ, Tree, create, parts, version
from tests.modules.tax.conftest import no_key

pytestmark = pytest.mark.usefixtures("app_redis")


async def test_preview_payload_with_warnings(session: AsyncSession) -> None:
    body = VersionIn.model_validate(version(
        content={"bn": {"body": "$\\frac{1}{$", "options": MCQ, "explanation": "$x^2$"}}))  # fmt: skip
    out = await qb.preview(session, "bn", payload=body)
    assert "katex-error" in out["html"]["body"]
    assert [o["label"] for o in out["html"]["options"]] == ["ka", "kha", "ga", "gha"]
    assert "katex" in out["html"]["explanation"]
    assert [w["field"] for w in out["warnings"]] == ["body"]


async def test_preview_cq_english_falls_back_to_bangla_prompts(session: AsyncSession) -> None:
    body = VersionIn.model_validate(version("cq", subparts=parts(4, 6),
        content={"bn": {"body": "উদ্দীপক"}, "en": {"body": "Stem"}}))  # fmt: skip
    out = await qb.preview(session, "en", payload=body)
    assert out["html"]["body"].count("qb-part-label") == 2
    assert "প্রশ্ন 1" in out["html"]["body"]
    assert out["html"]["options"] is None
    with pytest.raises(ValidationAppError):
        await qb.preview(session, "en", payload=VersionIn.model_validate(version()))


async def test_preview_stored_version(session: AsyncSession, author: uuid.UUID, tree: Tree) -> None:
    made = await create(session, author, tree)
    async with session.begin():
        out = await qb.preview(session, "bn", version_id=made.question_version_id)
        assert "বল কী?" in out["html"]["body"]
        assert out["warnings"] == []
        with pytest.raises(NotFoundError):
            await qb.preview(session, "bn", version_id=uuid.uuid4())
    with pytest.raises(ValueError, match="payload or a version"):
        await qb.preview(session, "bn")


async def test_preview_renderer_down_is_503(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "katex_node_bin", "/nonexistent/node")
    tex = version(content={"bn": {"body": "$x$", "options": MCQ}})
    with pytest.raises(UnavailableError):
        await qb.preview(session, "bn", payload=VersionIn.model_validate(tex))


async def test_note_create_and_edit_request_a_render(
    session: AsyncSession, author: uuid.UUID, tree: Tree, clock: FrozenClock
) -> None:
    actor = Actor(user_id=author, session_id=uuid.uuid4(), roles=frozenset({"content_lead"}),
                  audience="admin", sso=True, amr=("mfa",))  # fmt: skip
    body = NoteIn(node_id=tree.chapter, title_bn="নোট", body="সূত্র $E=mc^2$")
    note = await notes.create_note(session, actor, body, clock.now(), no_key(session, actor))
    note_id = uuid.UUID(note["id"])
    async with session.begin():
        assert await render_job.render_note(session, note_id)
        assert not await render_job.render_note(session, note_id)  # already drawn
        assert not await render_job.render_note(session, uuid.uuid4())
    await notes.update_note(session, actor, note_id, NotePatch(body="নতুন $\\frac{1}{$"),
                            clock.now())  # fmt: skip
    async with session.begin():
        types = (await session.scalars(select(OutboxEvent.event_type).where(
            OutboxEvent.aggregate_id == note_id))).all()  # fmt: skip
        assert list(types) == ["concept_note.ready_for_render"] * 2
        assert await render_job.render_note(session, note_id)
        drawn = await session.get(ConceptNote, note_id)
        assert drawn is not None
        assert "katex-error" in (drawn.rendered_html or "")
