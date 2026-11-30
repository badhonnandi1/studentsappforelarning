"""``qb.get_versions`` (06 §B.2, §C.6, §E): learner DTOs carry no key, order and language, the
``qv:`` cache holds selectable versions only and survives Redis being down."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from pydantic import ValidationError
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import use_client
from app.modules import qb
from tests.modules.qb.conftest import EN_BODY, Tree, create, release, version

pytestmark = pytest.mark.usefixtures("app_redis")


async def _read(
    session: AsyncSession, ids: list[uuid.UUID], **kw: object
) -> list[qb.QuestionVersionDTO]:
    async with session.begin():
        return await qb.get_versions(session, ids, **kw)  # type: ignore[arg-type]


async def test_learner_dto_has_no_key_model_answers_or_rubric(
    session: AsyncSession, author: uuid.UUID, tree: Tree
) -> None:
    mcq = await create(session, author, tree)
    cq = await create(session, author, tree, "cq")
    dtos = await _read(session, [cq.question_version_id, uuid.uuid4(), mcq.question_version_id,
                                 cq.question_version_id])  # fmt: skip
    assert [d.id for d in dtos] == [cq.question_version_id, mcq.question_version_id]
    written, choice = dtos
    assert choice.answer_key is None
    assert choice.content[0].explanation == "কারণ"
    assert (choice.type, written.type, len(written.subparts)) == ("mcq_single", "cq", 4)
    assert all(p.model_answer_bn is None and p.rubric == () for p in written.subparts)
    assert "answer_key" not in choice.model_dump(exclude_none=True)
    with pytest.raises(ValidationError):
        choice.marks = Decimal(5)  # type: ignore[misc]  # frozen


async def test_staff_dto_has_the_key_and_rubric(
    session: AsyncSession, author: uuid.UUID, tree: Tree
) -> None:
    cq = await create(session, author, tree, "cq")
    (dto,) = await _read(session, [cq.question_version_id], include_key=True)
    assert dto.answer_key == {"type": "cq"}
    assert dto.subparts[0].model_answer_bn == "উত্তর"
    assert [r.marks for r in dto.subparts[0].rubric] == [1]


async def test_lang_keeps_one_language(
    session: AsyncSession, author: uuid.UUID, tree: Tree
) -> None:
    both = version(content={"bn": version()["content"]["bn"], "en": EN_BODY})
    out = await create(session, author, tree, version=both)
    (en,) = await _read(session, [out.question_version_id], lang="en")
    (every,) = await _read(session, [out.question_version_id])
    assert [c.lang for c in en.content] == ["en"]
    assert [c.lang for c in every.content] == ["bn", "en"]


async def _bump(session: AsyncSession, version_id: uuid.UUID) -> None:
    """``difficulty_computed`` may change after publish, so a cached DTO shows the old value."""
    async with session.begin():
        await session.execute(text("UPDATE qbank.question_versions SET difficulty_computed = 0.9 "
                                   "WHERE id = :v"), {"v": version_id})  # fmt: skip


async def test_only_selectable_versions_are_cached(
    session: AsyncSession, author: uuid.UUID, tree: Tree, app_redis: Redis
) -> None:
    draft = await create(session, author, tree)
    pending = await create(session, author, tree)
    live = await create(session, author, tree)
    await release(session, pending.question_version_id, piped=False)
    await release(session, live.question_version_id)
    ids = [draft.question_version_id, pending.question_version_id, live.question_version_id]
    await _read(session, ids)
    assert await app_redis.keys("qv:*") == [f"qv:{live.question_version_id}:all:nk".encode()]
    for version_id in ids:
        await _bump(session, version_id)
    dtos = await _read(session, ids)
    assert [d.difficulty_computed is not None for d in dtos] == [True, True, False]
    await qb.forget_versions([live.question_version_id])
    assert await app_redis.keys("qv:*") == []
    assert (await _read(session, ids))[2].difficulty_computed is not None


async def test_redis_down_reads_from_the_database(
    session: AsyncSession, author: uuid.UUID, tree: Tree
) -> None:
    live = await create(session, author, tree)
    await release(session, live.question_version_id)
    use_client(Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2))
    (dto,) = await _read(session, [live.question_version_id])
    await qb.forget_versions([live.question_version_id])
    assert dto.selectable
    assert await _read(session, []) == []
