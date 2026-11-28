"""The ``search.index`` consumer (06 §C.1 step 7, §E): rows per language with ancestors and
syllabus, ``index_status`` set, correction and retire swap rows, and a node remap re-indexes."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import qb
from app.modules.nfr.internal.models import SearchDocument
from app.modules.nfr.internal.repositories import outbox
from app.modules.nfr.internal.services.consumer import consumers
from app.modules.qb.internal.models import QuestionVersion
from app.modules.qb.internal.services import authoring, search_index
from tests.modules.qb.conftest import MCQ, Tree, create, version
from tests.modules.tax.conftest import NOW

pytestmark = pytest.mark.usefixtures("app_redis")
CONTENT = {"bn": {"body": "নিউটনের সূত্র $F=ma$", "options": MCQ, "explanation": "কারণ"},
           "en": {"body": "Newton's law $F=ma$", "options": MCQ}}  # fmt: skip


async def _rows(session: AsyncSession, question_id: uuid.UUID) -> list[SearchDocument]:
    async with session.begin():
        stmt = select(SearchDocument).where(SearchDocument.question_id == question_id) \
            .order_by(SearchDocument.lang).execution_options(populate_existing=True)  # fmt: skip
        return list((await session.scalars(stmt)).all())


async def _drain(session: AsyncSession, question_id: uuid.UUID) -> list[str]:
    """Feed the question's unrelayed outbox events to the consumer, as the relay would."""
    spec = next(s for s in consumers() if s.name == search_index.CONSUMER)
    async with session.begin():
        events = [outbox.to_envelope(r) for r in await outbox.fetch_unrelayed(session, 200)]
        mine = [e for e in events if e.aggregate_id == question_id and e.type in spec.event_types]
        await spec.handler(session, mine)
        for row in await outbox.fetch_unrelayed(session, 200):
            row.relayed_at = NOW
    return [e.type for e in mine]


async def _publish(session: AsyncSession, version_id: uuid.UUID) -> None:
    async with session.begin():
        await qb.set_status(session, version_id, "published", now=NOW)


async def test_published_version_gets_a_row_per_language(
    session: AsyncSession, author: uuid.UUID, tree: Tree
) -> None:
    spec = next(s for s in consumers() if s.name == search_index.CONSUMER)
    assert spec.queue == "imports"
    made = await create(session, author, tree, version=version(content=CONTENT, tags=["board"]))
    await _publish(session, made.question_version_id)
    assert await _drain(session, made.question_id) == ["question.published"]
    bn, en = await _rows(session, made.question_id)
    assert (bn.lang, en.lang, bn.status, en.status) == ("bn", "en", "active", "active")
    assert set(bn.node_ids) == {tree.subject, tree.chapter}
    assert bn.syllabus_version_ids == [tree.version_id]
    assert bn.math_tokens[0] == "F=a*m"
    assert bn.question_type == "mcq_single"
    assert bn.metadata_["direct_node_ids"] == [str(tree.chapter)]
    assert bn.metadata_["tags"] == ["board"]
    assert bn.metadata_["has_explanation"] is True
    assert bn.metadata_["snippet_en"] == "Newton's law $F=ma$"
    async with session.begin():
        v = await session.get(QuestionVersion, made.question_version_id, populate_existing=True)
        assert v is not None
        assert v.index_status == "done"
    assert await search_index.reindex_question(session, uuid.uuid4(), NOW) is False


async def test_correction_and_retire_swap_rows(
    session: AsyncSession, author: uuid.UUID, tree: Tree
) -> None:
    made = await create(session, author, tree)
    await _publish(session, made.question_version_id)
    await _drain(session, made.question_id)
    async with session.begin():
        v2 = await authoring.new_version(session, made.question_id, author, None)
    await _publish(session, v2.question_version_id)
    assert await _drain(session, made.question_id) == ["question.published", "question.corrected"]
    rows = {(r.entity_id, r.status) for r in await _rows(session, made.question_id)}
    assert rows == {(made.question_version_id, "retired"), (v2.question_version_id, "active")}
    async with session.begin():
        await qb.set_status(session, v2.question_version_id, "retired", now=NOW)
    assert await _drain(session, made.question_id) == ["question.retired"]
    assert {r.status for r in await _rows(session, made.question_id)} == {"retired"}


async def test_node_remap_reindexes_under_the_new_nodes(
    session: AsyncSession, author: uuid.UUID, tree: Tree
) -> None:
    made = await create(session, author, tree)
    await _publish(session, made.question_version_id)
    await _drain(session, made.question_id)
    async with session.begin():
        old = await qb.set_node_map(session, made.question_id, [tree.subject], tree.subject,
                                    now=NOW)  # fmt: skip
    assert old == ([tree.chapter], tree.chapter)
    assert await _drain(session, made.question_id) == ["question.nodes_changed"]
    (row,) = await _rows(session, made.question_id)
    assert row.node_ids == [tree.subject]
    assert row.metadata_["primary_node_id"] == str(tree.subject)
