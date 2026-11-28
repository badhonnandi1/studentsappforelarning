"""The ``qb.render`` consumer (06 §C.5): draw versions and concept notes into ``rendered_*``.

- Batched per version: every language and field of a version goes to KaTeX in one call.
- Idempotent: a version already ``done`` with every language rendered is skipped, and a
  language whose ``content_sha256`` matches a finished render of another version (a
  copy-forward) reuses that HTML instead of calling KaTeX.
- A TeX error stores KaTeX's red fallback, records a ``rendering_failures`` row per field and
  sets ``render_status = failed`` (the version is then never selectable). Earlier open failures
  of the version are resolved first. A renderer outage raises, so the worker retries the job.
- The version's cached DTOs are dropped afterwards (``forget_versions``).
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import nfr
from app.modules.qb.contracts import events
from app.modules.qb.internal.models import CqSubpart, QvContent, RenderingFailure
from app.modules.qb.internal.render.content import Rendered, Source, render_sources
from app.modules.qb.internal.repositories import papers as papers_repo
from app.modules.qb.internal.repositories import questions as repo
from app.modules.qb.internal.repositories import render as render_repo
from app.modules.qb.internal.services.read import forget_versions
from app.modules.qb.internal.services.text import prompts

log = structlog.get_logger(__name__)
CONSUMER = "qb.render"


def _source(row: QvContent, parts: list[CqSubpart]) -> Source:
    labels = [p.label for p in parts]
    return Source(
        lang=row.lang, body=row.body, stimulus=row.stimulus, options=row.options or (),
        explanation=row.explanation, parts=list(zip(labels, prompts(row.lang, parts), strict=True)),
    )  # fmt: skip


def _store(row: QvContent, html: str | None, options: object, explanation: str | None) -> None:
    row.rendered_html, row.rendered_explanation = html, explanation
    row.rendered_options = options  # type: ignore[assignment]


async def render_version(session: AsyncSession, version_id: uuid.UUID) -> str | None:
    """Render one version; return the new ``render_status`` (``None`` when skipped)."""
    version = await repo.lock_version(session, version_id)
    if version is None:
        log.warning("qb_render_missing_version", question_version_id=str(version_id))
        return None
    rows = await repo.content_of(session, version_id)
    if version.render_status == "done" and all(r.rendered_html is not None for r in rows):
        return None
    parts = [part for part, _ in await repo.subparts_of(session, version_id)]
    reuse = await render_repo.finished(
        session, [(r.lang, r.content_sha256) for r in rows], exclude=version_id
    )
    todo = [r for r in rows if (r.lang, r.content_sha256) not in reuse]
    drawn: list[Rendered] = await render_sources([_source(r, parts) for r in todo])
    for row in rows:
        if (done := reuse.get((row.lang, row.content_sha256))) is not None:
            _store(row, done.rendered_html, done.rendered_options, done.rendered_explanation)
    await render_repo.resolve_failures(session, version_id)
    for row, out in zip(todo, drawn, strict=True):
        _store(row, out.html, out.options, out.explanation)
        session.add_all(
            RenderingFailure(question_version_id=version_id, lang=row.lang, field=name, error=err)
            for name, err in out.failures
        )
    failed = any(out.failures for out in drawn)
    version.render_status = "failed" if failed else "done"
    await session.flush()
    await forget_versions([version_id])
    log.info("qb_rendered", question_version_id=str(version_id), status=version.render_status,
             reused=len(rows) - len(todo))  # fmt: skip
    return version.render_status


async def render_note(session: AsyncSession, note_id: uuid.UUID) -> bool:
    """Render a concept note's body (a note has one text, so it renders as ``bn``)."""
    note = await papers_repo.get_note(session, note_id, lock=True)
    if note is None or note.rendered_html is not None:
        return False
    (out,) = await render_sources([Source(lang="bn", body=note.body)])
    note.rendered_html = out.html
    if out.failures:  # no failures table for notes: editors see KaTeX's red fallback
        log.warning("qb_note_render_failed", concept_note_id=str(note_id))
    await session.flush()
    return True


@nfr.consumer(CONSUMER, [events.VERSION_READY_FOR_RENDER, events.NOTE_READY_FOR_RENDER],
              queue="imports")  # fmt: skip
async def handle(session: AsyncSession, batch: list[nfr.EventEnvelope]) -> None:
    kinds: dict[str, Callable[[AsyncSession, uuid.UUID], Awaitable[object]]] = {
        events.VERSION_READY_FOR_RENDER: render_version,
        events.NOTE_READY_FOR_RENDER: render_note,
    }
    for kind, render in kinds.items():
        for target in dict.fromkeys(e.aggregate_id for e in batch if e.type == kind):
            await render(session, target)
