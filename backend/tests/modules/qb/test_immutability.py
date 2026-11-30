"""Published and retired versions never change (06 §B.2, F.1 #3): the trigger, as ``app_rw``."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.modules.qb.conftest import Tree, create


async def _sql(session: AsyncSession, sql: str, **params: object) -> None:
    async with session.begin():
        await session.execute(text(sql), params)


async def _rejected(session: AsyncSession, sql: str, **params: object) -> None:
    with pytest.raises(DBAPIError, match=r"immutable|only go to retired"):
        await _sql(session, sql, **params)


@pytest.fixture
async def published(session: AsyncSession, author: uuid.UUID, tree: Tree) -> uuid.UUID:
    out = await create(session, author, tree, "cq")
    await _sql(session, "UPDATE qbank.question_versions SET status = 'published' WHERE id = :v",
               v=out.question_version_id)  # fmt: skip
    return out.question_version_id


async def test_content_of_a_published_version_cannot_change(
    session: AsyncSession, published: uuid.UUID
) -> None:
    for sql in (
        "UPDATE qbank.question_versions SET marks = 2 WHERE id = :v",
        "UPDATE qbank.question_versions SET answer_key = '{}'::jsonb WHERE id = :v",
        "DELETE FROM qbank.question_versions WHERE id = :v",
        "UPDATE qbank.qv_content SET body = 'changed' WHERE question_version_id = :v",
        "DELETE FROM qbank.qv_content WHERE question_version_id = :v",
        "INSERT INTO qbank.qv_content (question_version_id, lang, body, content_sha256) "
        "VALUES (:v, 'en', 'new', '\\x00')",
        "UPDATE qbank.cq_subparts SET prompt_bn = 'x' WHERE question_version_id = :v",
        "UPDATE qbank.rubric_points SET marks = 9 WHERE subpart_id IN "
        "(SELECT id FROM qbank.cq_subparts WHERE question_version_id = :v)",
        "DELETE FROM qbank.cq_subparts WHERE question_version_id = :v",
        "UPDATE qbank.question_versions SET status = 'draft' WHERE id = :v",
    ):
        try:
            await _rejected(session, sql, v=published)
        except BaseException as exc:
            raise AssertionError(sql) from exc


async def test_pipeline_columns_and_retire_are_allowed(
    session: AsyncSession, published: uuid.UUID
) -> None:
    await _sql(session, "UPDATE qbank.question_versions SET render_status = 'done', index_status = 'done', "
               "difficulty_computed = 0.5 WHERE id = :v", v=published)  # fmt: skip
    await _sql(session, "UPDATE qbank.qv_content SET rendered_html = '<p>x</p>' "
               "WHERE question_version_id = :v", v=published)  # fmt: skip
    await _sql(session, "UPDATE qbank.question_versions SET status = 'retired', retired_at = now() WHERE id = :v",
               v=published)  # fmt: skip
    await _rejected(session, "UPDATE qbank.qv_content SET body = 'x' WHERE question_version_id = :v",
                    v=published)  # fmt: skip
    await _rejected(
        session,
        "UPDATE qbank.question_versions SET status = 'published' WHERE id = :v",
        v=published,
    )


async def test_drafts_stay_editable(session: AsyncSession, author: uuid.UUID, tree: Tree) -> None:
    out = await create(session, author, tree, "cq")
    await _sql(session, "UPDATE qbank.qv_content SET body = 'edited' WHERE question_version_id = :v",
               v=out.question_version_id)  # fmt: skip
    await _sql(session, "DELETE FROM qbank.cq_subparts WHERE question_version_id = :v",
               v=out.question_version_id)  # rubric points cascade  # fmt: skip


async def test_unknown_rights_cannot_be_published(
    session: AsyncSession, author: uuid.UUID, tree: Tree
) -> None:
    out = await create(session, author, tree, source_rights="unknown")
    with pytest.raises(IntegrityError, match="ck_questions_rights"):
        await _sql(session, "UPDATE qbank.questions SET status = 'published' WHERE id = :q",
                   q=out.question_id)  # fmt: skip
