"""Tree edits (06 §E): depths and levels, subtree moves, reorder, deactivate, conflicts."""

from __future__ import annotations

import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security.actor import Actor
from app.modules import tax
from app.modules.ops.internal.models import AuditLog
from app.modules.tax.internal.models import TaxonomyNode
from app.modules.tax.internal.repositories import tracks
from app.modules.tax.internal.schemas.admin import NodePatch, VersionPatch
from app.modules.tax.internal.services import catalog, read_cache, tree
from tests.modules.tax.conftest import NOW, add, make_track


async def _node(session: AsyncSession, node_id: object) -> TaxonomyNode:
    row = await session.get(TaxonomyNode, node_id, populate_existing=True)
    await session.commit()  # end the read so the next service call can begin()
    assert row is not None
    return row


async def test_create_sets_depth_level_and_path(session: AsyncSession, curator: Actor) -> None:
    built = await make_track(session, curator)
    physics = await add(session, curator, built.version_id, "physics", "subject")
    motion = await add(session, curator, built.version_id, "physics.motion", "chapter", physics)
    row = await _node(session, motion)
    assert (row.depth, row.level_code, row.parent_id) == (2, "chapter", physics)
    assert row.path == f"{physics.hex}.{motion.hex}"
    actions = await session.scalars(
        select(AuditLog.action).where(AuditLog.target_id == str(motion))
    )
    assert list(actions) == ["tax.node.create"]


async def test_level_mismatch_parent_and_duplicate_errors(
    session: AsyncSession, curator: Actor
) -> None:
    built = await make_track(session, curator)
    other = await make_track(session, curator)
    physics = await add(session, curator, built.version_id, "physics", "subject")
    foreign = await add(session, curator, other.version_id, "math", "subject")
    cases = [
        ("chapter", None, "x", "level_mismatch"),
        ("subject", physics, "y", "level_mismatch"),
        ("chapter", foreign, "z", "invalid_parent"),
        ("subject", None, "physics", "duplicate_stable_key"),
    ]
    for level, parent, key, code in cases:
        with pytest.raises(AppError) as caught:
            await add(session, curator, built.version_id, key, level, parent)
        assert caught.value.code == code


async def test_move_rewrites_every_descendant_path(session: AsyncSession, curator: Actor) -> None:
    built = await make_track(session, curator)
    a = await add(session, curator, built.version_id, "a", "subject")
    b = await add(session, curator, built.version_id, "b", "subject")
    ch = await add(session, curator, built.version_id, "a.ch", "chapter", a)
    t1 = await add(session, curator, built.version_id, "a.ch.t1", "topic", ch)
    t2 = await add(session, curator, built.version_id, "a.ch.t2", "topic", ch)
    await tree.update_node(session, curator, ch, NodePatch(parent_id=b), None, NOW)
    assert (await _node(session, ch)).path == f"{b.hex}.{ch.hex}"
    for topic in (t1, t2):
        row = await _node(session, topic)
        assert row.path == f"{b.hex}.{ch.hex}.{topic.hex}"
        assert row.depth == 3
    async with session.begin():
        assert await tax.is_descendant(session, t1, b)
        assert not await tax.is_descendant(session, t1, a)
        chain = await tax.get_ancestors(session, [t2])
    assert [n.id for n in chain[t2]] == [b, ch]


async def test_invalid_moves(session: AsyncSession, curator: Actor) -> None:
    built = await make_track(session, curator)
    a = await add(session, curator, built.version_id, "a", "subject")
    ch = await add(session, curator, built.version_id, "a.ch", "chapter", a)
    topic = await add(session, curator, built.version_id, "a.ch.t", "topic", ch)
    ch2 = await add(session, curator, built.version_id, "a.ch2", "chapter", a)
    for node_id, parent in ((ch, topic), (ch, ch2), (ch, None), (topic, a)):
        with pytest.raises(AppError) as caught:
            await tree.update_node(
                session, curator, node_id, NodePatch(parent_id=parent), None, NOW
            )
        assert caught.value.code == "invalid_move"


async def test_reorder_and_stale_if_match(session: AsyncSession, curator: Actor) -> None:
    built = await make_track(session, curator)
    a = await add(session, curator, built.version_id, "a", "subject", sort=10)
    first, etag = await tree.update_node(session, curator, a, NodePatch(sort=30), None, NOW)
    assert first["sort"] == 30
    _, newer = await tree.update_node(session, curator, a, NodePatch(sort=20), etag, NOW)
    assert newer != etag
    with pytest.raises(AppError) as caught:
        await tree.update_node(session, curator, a, NodePatch(sort=5), etag, NOW)
    assert caught.value.code == "version_conflict"
    with pytest.raises(AppError):
        await tree.update_node(session, curator, a, NodePatch(name_bn=None), None, NOW)


async def test_deactivate_hides_subtree_from_public_tree(
    session: AsyncSession, curator: Actor, app_redis: Redis
) -> None:
    del app_redis
    built = await make_track(session, curator)
    a = await add(session, curator, built.version_id, "a", "subject")
    ch = await add(session, curator, built.version_id, "a.ch", "chapter", a)
    await add(session, curator, built.version_id, "a.ch.t", "topic", ch)
    b = await add(session, curator, built.version_id, "b", "subject")
    await catalog.update_version(
        session, curator, built.version_id, VersionPatch(status="active"), NOW
    )
    await tree.update_node(session, curator, a, NodePatch(is_active=False), None, NOW)
    async with session.begin():
        version = await tracks.get_version(session, built.version_id)
        assert version is not None
        visible = await read_cache.visible_nodes(session, version)
    assert [n["id"] for n in visible] == [str(b)]


async def test_retired_version_refuses_edits(session: AsyncSession, curator: Actor) -> None:
    built = await make_track(session, curator)
    await catalog.update_version(
        session, curator, built.version_id, VersionPatch(status="retired"), NOW
    )
    with pytest.raises(AppError) as caught:
        await add(session, curator, built.version_id, "a", "subject")
    assert caught.value.code == "version_retired"
