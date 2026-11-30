"""Copy-forward (06 §C.4): same structure and ``stable_key``s, new ids, empty draft target."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security.actor import Actor
from app.modules import tax
from app.modules.tax.internal.repositories import tracks
from app.modules.tax.internal.schemas.admin import VersionIn
from app.modules.tax.internal.services import catalog, copy_forward
from tests.modules.tax.conftest import NOW, add, make_track, no_key


async def _tree(session: AsyncSession, version_id: uuid.UUID) -> tax.TreeDTO:
    async with session.begin():
        found = await tax.get_tree(session, version_id)
    assert found is not None
    return found


def _shape(found: tax.TreeDTO) -> set[tuple[str, str | None, int, str]]:
    key_of = {n.id: n.stable_key for n in found.nodes}
    return {
        (n.stable_key, None if n.parent_id is None else key_of[n.parent_id], n.depth, n.level_code)
        for n in found.nodes
    }


async def test_clone_keeps_keys_and_structure_with_new_ids(
    session: AsyncSession, curator: Actor
) -> None:
    built = await make_track(session, curator, year=2027)
    a = await add(session, curator, built.version_id, "a", "subject")
    ch = await add(session, curator, built.version_id, "a.ch", "chapter", a)
    await add(session, curator, built.version_id, "a.ch.t", "topic", ch)
    await add(session, curator, built.version_id, "b", "subject")
    body = VersionIn(track_id=built.track_id, year=2028, copy_from_version_id=built.version_id)
    out = await catalog.create_version(session, curator, body, NOW, no_key(session, curator))
    old, new = await _tree(session, built.version_id), await _tree(session, uuid.UUID(out["id"]))
    assert _shape(new) == _shape(old)
    assert {n.id for n in new.nodes}.isdisjoint({n.id for n in old.nodes})
    new_ids = {n.id.hex for n in new.nodes}
    assert all(set(n.path.split(".")) <= new_ids for n in new.nodes)
    assert out["status"] == "draft"


async def test_copy_from_other_track_is_422(session: AsyncSession, curator: Actor) -> None:
    built = await make_track(session, curator, year=2027)
    other = await make_track(session, curator, year=2027)
    body = VersionIn(track_id=built.track_id, year=2028, copy_from_version_id=other.version_id)
    with pytest.raises(AppError) as caught:
        await catalog.create_version(session, curator, body, NOW, no_key(session, curator))
    assert caught.value.code == "other_track"


async def test_target_must_be_an_empty_draft(session: AsyncSession, curator: Actor) -> None:
    built = await make_track(session, curator, year=2027)
    await add(session, curator, built.version_id, "a", "subject")
    async with session.begin():
        version = await tracks.get_version(session, built.version_id)
        assert version is not None
        with pytest.raises(AppError) as caught:
            await copy_forward.copy_into(session, version, version, NOW)
    assert caught.value.code == "target_not_empty"


async def test_duplicate_year_is_409(session: AsyncSession, curator: Actor) -> None:
    built = await make_track(session, curator, year=2027)
    with pytest.raises(AppError) as caught:
        await catalog.create_version(
            session, curator, VersionIn(track_id=built.track_id, year=2027), NOW,
            no_key(session, curator),
        )  # fmt: skip
    assert caught.value.code == "duplicate"
