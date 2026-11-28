"""The ``search.index`` consumer (06 §C.1 step 7): keep a question's search rows in step.

It lives in QB, not NFR as 06 places it: NFR may not import QB (module edges), and the rows
are built from QB tables. NFR owns the table and derives the search columns
(``nfr.index_documents``).

The unit is the question, so the outcome does not depend on event order: its published
version gets one active row per language, every other version's rows are retired, and the
published version's ``index_status`` becomes ``done``. ``question.published``,
``question.corrected``, ``question.retired`` and ``question.nodes_changed`` all lead here.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import nfr, tax
from app.modules.qb.contracts import events
from app.modules.qb.internal.models import Question, QuestionVersion, QvContent
from app.modules.qb.internal.repositories import questions as repo
from app.modules.qb.internal.services.read import forget_versions
from app.modules.qb.internal.services.text import prompts

log = structlog.get_logger(__name__)
CONSUMER = "search.index"
SNIPPET = 160
KINDS = (events.PUBLISHED, events.CORRECTED, events.RETIRED, events.NODES_CHANGED)


def snippet(text: str | None) -> str | None:
    return None if text is None else " ".join(text.split())[:SNIPPET]


def _texts(row: QvContent, part_prompts: list[str]) -> list[str]:
    options = [str(o.get("text", "")) for o in row.options or ()]
    return [row.body, row.stimulus or "", *options, row.explanation or "", *part_prompts]


def _metadata(
    question: Question, version: QuestionVersion, direct: list[uuid.UUID], primary: uuid.UUID,
    rows: list[QvContent],
) -> dict[str, Any]:  # fmt: skip
    by_lang = {r.lang: r.body for r in rows}
    return {
        "type": question.type, "version_no": version.version_no,
        "direct_node_ids": [str(n) for n in direct], "primary_node_id": str(primary),
        "source_board": version.source_board, "bloom": version.bloom_level,
        "tags": list(version.tags), "rights": question.source_rights,
        "author_id": str(version.authored_by),
        "has_explanation": any(r.explanation for r in rows),
        "snippet_bn": snippet(by_lang.get("bn")), "snippet_en": snippet(by_lang.get("en")),
    }  # fmt: skip


async def _docs(
    session: AsyncSession, question: Question, version: QuestionVersion
) -> list[nfr.SearchDoc]:
    mapped = await repo.node_map(session, question.id)
    direct = [m.node_id for m in mapped]
    primary = next(m.node_id for m in mapped if m.is_primary)
    chains = await tax.get_ancestors(session, direct)
    nodes = await tax.get_nodes(session, direct)
    node_ids = list(dict.fromkeys([*direct, *(n.id for c in chains.values() for n in c)]))
    syllabus = list(dict.fromkeys(n.syllabus_version_id for n in nodes))
    rows = await repo.content_of(session, version.id)
    parts = [part for part, _ in await repo.subparts_of(session, version.id)]
    meta = _metadata(question, version, direct, primary, rows)
    return [
        nfr.SearchDoc(
            entity_id=version.id, lang=row.lang,  # type: ignore[arg-type]
            texts=_texts(row, prompts(row.lang, parts)), question_id=question.id,
            question_version_id=version.id, tenant_id=question.tenant_id, node_ids=node_ids,
            syllabus_version_ids=syllabus, question_type=question.type,
            difficulty=version.difficulty_author, source_kind=version.source_kind,
            source_year=version.source_year, metadata=meta,
        )
        for row in rows
    ]  # fmt: skip


async def reindex_question(session: AsyncSession, question_id: uuid.UUID, now: datetime) -> bool:
    """Bring the question's rows in line; return whether a published version was indexed."""
    question = await repo.get(session, question_id)
    if question is None:
        log.warning("search_index_missing_question", question_id=str(question_id))
        return False
    versions = await repo.versions_of(session, question_id)
    live = next((v for v in versions if v.status == "published"), None)
    others = [v.id for v in versions if v is not live]
    await nfr.set_document_status(session, others, "retired", now=now)
    if live is None:
        return False
    await nfr.index_documents(session, await _docs(session, question, live), now=now)
    if live.index_status != "done":
        live.index_status = "done"
        await session.flush()
        await forget_versions([live.id])
    return True


@nfr.consumer(CONSUMER, list(KINDS), queue="imports")
async def handle(session: AsyncSession, batch: list[nfr.EventEnvelope]) -> None:
    now = datetime.now(UTC)
    for question_id in dict.fromkeys(e.aggregate_id for e in batch if e.type in KINDS):
        await reindex_question(session, question_id, now)
