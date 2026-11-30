"""``qb.get_selectable_versions`` (06 §B.2, v2 §7.1 step 6): only published, rendered and indexed
versions, filtered by node subtree, type, difficulty, source, tenant, language and exclusions."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security.actor import Actor
from app.modules import qb
from tests.modules.qb.conftest import EN_BODY, Tree, create, release, version
from tests.modules.tax.conftest import add


async def _pick(session: AsyncSession, **filters: Any) -> list[uuid.UUID]:
    async with session.begin():
        found = await qb.get_selectable_versions(session, qb.SelectableFilter(**filters))
    return [c.question_version_id for c in found]


async def _live(session: AsyncSession, author: uuid.UUID, tree: Tree, *args: Any,
                **over: Any) -> uuid.UUID:  # fmt: skip
    out = await create(session, author, tree, *args, **over)
    await release(session, out.question_version_id)
    return out.question_version_id


async def test_only_released_versions_are_candidates(
    session: AsyncSession, author: uuid.UUID, tree: Tree
) -> None:
    await create(session, author, tree)
    pending = await create(session, author, tree)
    await release(session, pending.question_version_id, piped=False)
    live = await _live(session, author, tree)
    assert await _pick(session) == [live]
    async with session.begin():
        (candidate,) = await qb.get_selectable_versions(session, qb.SelectableFilter())
    assert (candidate.type, candidate.marks, candidate.family_id) == (
        "mcq_single",
        Decimal(1),
        None,
    )


async def test_node_filter_includes_descendants_unless_asked(
    session: AsyncSession, author: uuid.UUID, tree: Tree, curator: Actor
) -> None:
    other = await add(session, curator, tree.version_id, "chem", "subject")
    in_chapter = await _live(session, author, tree)
    in_chem = await _live(session, author, tree, node_ids=[other], primary_node_id=other)
    assert await _pick(session, node_ids=(tree.subject,)) == [in_chapter]
    assert await _pick(session, node_ids=(tree.subject,), include_descendants=False) == []
    assert sorted(await _pick(session, node_ids=(tree.chapter, other))) == sorted(
        [in_chapter, in_chem]
    )


@pytest.mark.parametrize(
    ("filters", "expect"),
    [
        ({"types": ("numeric",)}, ["numeric"]),
        ({"difficulty": (4, 5)}, ["hard"]),
        ({"source_kind": "board", "source_board": "dhaka", "source_year": 2024}, ["board"]),
        ({"source_board": "dhaka", "source_year": 2023}, []),
        ({"lang": "en"}, ["english"]),
        ({"lang": "bn"}, ["numeric", "hard", "board", "english"]),
    ],
)
async def test_attribute_filters(
    session: AsyncSession, author: uuid.UUID, tree: Tree, filters: dict[str, Any],
    expect: list[str],
) -> None:  # fmt: skip
    made = {
        "numeric": await _live(session, author, tree, "numeric"),
        "hard": await _live(session, author, tree, version=version(difficulty_author=5)),
        "board": await _live(session, author, tree, version=version(
            source={"kind": "board", "board": "dhaka", "year": 2024})),
        "english": await _live(session, author, tree, version=version(
            content={"bn": version()["content"]["bn"], "en": EN_BODY})),
    }  # fmt: skip
    names = {v: k for k, v in made.items()}
    assert [names[i] for i in await _pick(session, **filters)] == expect


async def test_tenant_and_exclusions(session: AsyncSession, author: uuid.UUID, tree: Tree) -> None:
    platform = await _live(session, author, tree)
    tenant, other = uuid.uuid4(), uuid.uuid4()
    own = await _live(session, author, tree)
    async with session.begin():
        await session.execute(text("UPDATE qbank.questions SET tenant_id = :t WHERE id = "
                                   "(SELECT question_id FROM qbank.question_versions WHERE id = :v)"),
                              {"t": tenant, "v": own})  # fmt: skip
    assert await _pick(session) == [platform]
    assert await _pick(session, tenant_id=tenant) == [platform, own]
    assert await _pick(session, tenant_id=other) == [platform]
    assert await _pick(session, tenant_id=tenant, exclude_ids=(platform,)) == [own]
    assert await _pick(session, tenant_id=tenant, limit=1) == [platform]


async def test_candidates_carry_bloom_and_primary_node_and_filter_by_unit_and_ids(
    session: AsyncSession, author: uuid.UUID, tree: Tree
) -> None:
    unit_a = await _live(session, author, tree, version=version(
        bloom_level="application", source={"kind": "admission", "unit": "ka", "exam_name": "DU"}))  # fmt: skip
    other = await _live(session, author, tree)
    async with session.begin():
        found = await qb.get_selectable_versions(session, qb.SelectableFilter(source_unit="ka"))
        (row,) = found
        by_id = await qb.get_selectable_versions(session, qb.SelectableFilter(
            question_ids=(row.question_id,)))  # fmt: skip
    assert (row.question_version_id, row.bloom_level, row.primary_node_id) == (
        unit_a, "application", tree.chapter)  # fmt: skip
    assert [c.question_version_id for c in by_id] == [unit_a]
    assert await _pick(session, source_exam_name="DU") == [unit_a]
    assert other not in await _pick(session, source_unit="ka")
