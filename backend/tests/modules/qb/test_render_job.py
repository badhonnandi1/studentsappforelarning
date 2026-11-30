"""The ``qb.render`` consumer (06 §C.5, §E): KaTeX into ``rendered_*``, failures recorded,
copy-forward renders reused, redelivery skipped, and the version event routed to the consumer."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.modules import qb
from app.modules.nfr.internal.repositories import outbox
from app.modules.nfr.internal.services.consumer import consumers
from app.modules.qb.internal.models import QuestionVersion, QvContent, RenderingFailure
from app.modules.qb.internal.render import katex_cli, render_job
from app.modules.qb.internal.services import authoring
from tests.modules.qb.conftest import MCQ, Tree, create, release, version

pytestmark = pytest.mark.usefixtures("app_redis")
OPTIONS = [{**o, "text": f"$x_{n}$"} for n, o in enumerate(MCQ)]
BODY = "ভগ্নাংশ $\\frac{1}{2}$ এবং ১২৩ <script>alert(1)</script><img src=x onerror=alert(1)>"


async def _render(session: AsyncSession, version_id: uuid.UUID) -> str | None:
    async with session.begin():
        return await render_job.render_version(session, version_id)


async def _state(
    session: AsyncSession, version_id: uuid.UUID
) -> tuple[QuestionVersion, list[QvContent], list[RenderingFailure]]:
    async with session.begin():
        v = await session.get(QuestionVersion, version_id, populate_existing=True)
        rows = (await session.scalars(select(QvContent).where(
            QvContent.question_version_id == version_id).execution_options(
            populate_existing=True))).all()  # fmt: skip
        failures = (await session.scalars(select(RenderingFailure).where(
            RenderingFailure.question_version_id == version_id))).all()  # fmt: skip
        assert v is not None
        return v, list(rows), list(failures)


async def test_renders_tex_bangla_options_and_sanitises(
    session: AsyncSession, author: uuid.UUID, tree: Tree
) -> None:
    content = {"bn": {"body": BODY, "options": OPTIONS, "explanation": "$$a^2+b^2$$"}}
    made = await create(session, author, tree, version=version(content=content))
    assert await _render(session, made.question_version_id) == "done"
    v, (row,), failures = await _state(session, made.question_version_id)
    assert (v.render_status, failures) == ("done", [])
    html = row.rendered_html or ""
    assert html.startswith('<div class="qb-body">')
    assert 'class="katex"' in html
    assert "<mfrac>" in html
    assert "ভগ্নাংশ" in html
    assert "১২৩" in html
    assert "<script" not in html
    assert "onerror" not in html
    assert "<img>" in html  # the src was not a media placeholder
    assert row.rendered_options is not None
    assert [o["label"] for o in row.rendered_options] == ["ka", "kha", "ga", "gha"]
    assert "katex" in row.rendered_options[0]["html"]
    assert "katex-display" in (row.rendered_explanation or "")
    assert await _render(session, made.question_version_id) is None  # redelivery: skipped


async def test_cq_parts_render_into_the_body(
    session: AsyncSession, author: uuid.UUID, tree: Tree
) -> None:
    made = await create(session, author, tree, "cq")
    await _render(session, made.question_version_id)
    _, (row,), _ = await _state(session, made.question_version_id)
    html = row.rendered_html or ""
    assert '<ol class="qb-parts">' in html
    assert html.count('<span class="qb-part-label">') == 4
    assert "প্রশ্ন ৪" not in html  # digits are not rewritten
    assert "প্রশ্ন 4" in html


async def test_invalid_tex_is_recorded_not_fatal(
    session: AsyncSession, author: uuid.UUID, tree: Tree
) -> None:
    content = {"bn": {"body": "ভুল $\\frac{1}{$ আর $\\notacommand$", "options": MCQ}}
    made = await create(session, author, tree, version=version(content=content))
    assert await _render(session, made.question_version_id) == "failed"
    v, (row,), failures = await _state(session, made.question_version_id)
    assert v.render_status == "failed"
    assert [(f.lang, f.field) for f in failures] == [("bn", "body")]
    assert failures[0].resolved_at is None
    assert "katex-error" in (row.rendered_html or "")  # editors still see the source
    async with session.begin():
        await session.execute(update(QvContent).where(
            QvContent.question_version_id == made.question_version_id).values(body="ঠিক $x$"))  # fmt: skip
    session.expire_all()  # a real job runs in a fresh session
    assert await _render(session, made.question_version_id) == "done"
    _, _, failures = await _state(session, made.question_version_id)
    assert failures[0].resolved_at is not None


async def test_copy_forward_reuses_a_finished_render(
    session: AsyncSession, author: uuid.UUID, tree: Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = await create(session, author, tree)
    await _render(session, made.question_version_id)
    await release(session, made.question_version_id)
    async with session.begin():
        nxt = await authoring.new_version(session, made.question_id, author, None)
    calls: list[int] = []

    async def counting(items: object, **kw: object) -> dict[str, object]:
        calls.append(len(items))  # type: ignore[arg-type]
        return {}

    monkeypatch.setattr(katex_cli, "render", counting)
    assert await _render(session, nxt.question_version_id) == "done"
    _, (old,), _ = await _state(session, made.question_version_id)
    _, (new,), _ = await _state(session, nxt.question_version_id)
    assert new.content_sha256 == old.content_sha256
    assert new.rendered_html == old.rendered_html
    assert calls == [0]  # nothing left to draw


async def test_consumer_routes_version_and_note_events(
    session: AsyncSession, author: uuid.UUID, tree: Tree, clock: FrozenClock
) -> None:
    spec = next(s for s in consumers() if s.name == render_job.CONSUMER)
    assert spec.queue == "imports"
    made = await create(session, author, tree)
    async with session.begin():
        await qb.request_render(session, made.question_id, made.question_version_id,
                                now=clock.now())  # fmt: skip
    async with session.begin():
        events = [outbox.to_envelope(r) for r in await outbox.fetch_unrelayed(session, 50)]
        mine = [e for e in events if e.aggregate_id == made.question_version_id]
        assert [e.type for e in mine] == ["question.version_ready_for_render"]
        await spec.handler(session, [*mine, mine[0]])
    v, _, _ = await _state(session, made.question_version_id)
    assert v.render_status == "done"
