"""Tree import (06 §E): any row order, row errors write nothing, idempotent re-import; the
curriculum seed loads and reloads cleanly."""

from __future__ import annotations

import uuid
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security.actor import Actor
from app.modules import ops, tax
from app.modules.tax.internal.repositories import tracks
from app.modules.tax.internal.services import tree_import
from scripts import seed_curriculum
from tests.modules.tax.conftest import NOW, make_track

SYSTEM = ops.AuditActor.system()
CSV = b"""stable_key,parent_key,level_code,name_bn,name_en,sort,is_free
p.ch1.t1,p.ch1,topic,t1,Topic 1,10,true
p.ch1,p,chapter,c1,Chapter 1,10,
p,,subject,p,Physics,10,
p.ch2,p,chapter,c2,Chapter 2,20,
"""


async def _count(session: AsyncSession, version_id: uuid.UUID) -> int:
    async with session.begin():
        found = await tax.get_tree(session, version_id)
    return 0 if found is None else len(found.nodes)


async def test_parents_out_of_order_then_idempotent(session: AsyncSession, curator: Actor) -> None:
    built = await make_track(session, curator)
    rows = tree_import.parse(CSV, "csv")
    first = await tree_import.import_tree(session, SYSTEM, built.version_id, rows, NOW)
    assert (first.created, first.errors) == (4, [])
    again = await tree_import.import_tree(session, SYSTEM, built.version_id, rows, NOW)
    assert (again.created, again.updated, again.unchanged) == (0, 0, 4)
    renamed = [{**r, "name_en": "Kinematics"} if r["stable_key"] == "p.ch2" else r for r in rows]
    third = await tree_import.import_tree(session, SYSTEM, built.version_id, renamed, NOW)
    assert (third.updated, third.unchanged) == (1, 3)
    async with session.begin():
        found = await tax.get_tree(session, built.version_id)
    assert found is not None
    topic = next(n for n in found.nodes if n.stable_key == "p.ch1.t1")
    assert (topic.depth, topic.is_free) == (3, True)


async def test_row_errors_write_nothing(session: AsyncSession, curator: Actor) -> None:
    built = await make_track(session, curator)
    rows = [
        {"stable_key": "p", "level_code": "subject", "name_bn": "p", "name_en": "P"},
        {"stable_key": "p.x", "parent_key": "ghost", "level_code": "chapter", "name_bn": "x",
         "name_en": "X"},
        {"stable_key": "p.y", "parent_key": "p", "level_code": "topic", "name_bn": "y",
         "name_en": "Y"},
        {"stable_key": "loop", "parent_key": "loop", "level_code": "subject", "name_bn": "l",
         "name_en": "L"},
        {"stable_key": "BAD KEY", "level_code": "subject", "name_bn": "b", "name_en": "B"},
        {"stable_key": "p", "level_code": "subject", "name_bn": "p", "name_en": "P"},
    ]  # fmt: skip
    result = await tree_import.import_tree(session, SYSTEM, built.version_id, rows, NOW)
    errors = {(e["row"], e["error"]) for e in result.errors}
    assert errors == {(2, "unknown_parent"), (3, "level_mismatch"), (4, "parent_cycle"),
                      (5, "invalid"), (6, "duplicate_stable_key")}  # fmt: skip
    assert await _count(session, built.version_id) == 0


async def test_changed_parent_is_a_row_error(session: AsyncSession, curator: Actor) -> None:
    built = await make_track(session, curator)
    rows = tree_import.parse(CSV, "csv")
    await tree_import.import_tree(session, SYSTEM, built.version_id, rows, NOW)
    moved = [{**r, "parent_key": "p.ch2"} if r["stable_key"] == "p.ch1.t1" else r for r in rows]
    result = await tree_import.import_tree(session, SYSTEM, built.version_id, moved, NOW)
    assert [e["error"] for e in result.errors] == ["parent_changed"]


def test_parse_json_and_reject_non_arrays() -> None:
    assert tree_import.parse(b'[{"stable_key": "a"}]', "json") == [{"stable_key": "a"}]
    try:
        tree_import.parse(b'{"stable_key": "a"}', "json")
    except ValueError:
        return
    raise AssertionError("a JSON object must be rejected")


async def test_seed_loads_and_reloads(session: AsyncSession) -> None:
    seed_dir = Path(seed_curriculum.SEED_DIR)
    first = await seed_curriculum.seed(session, seed_dir, NOW)
    assert any(line.startswith("ssc 2028 active: +") for line in first)
    second = await seed_curriculum.seed(session, seed_dir, NOW)
    assert all(" +0 ~0 =" in line for line in second)
    async with session.begin():
        ssc = await tracks.track_by_code(session, "ssc")
        assert ssc is not None
        version = await tracks.version_for_year(session, ssc.id, 2028)
        assert version is not None
        found = await tax.get_tree(session, version.id)
    assert found is not None
    chapters = [n for n in found.nodes if n.stable_key.startswith("science.physics.ch")]
    assert len(chapters) == 14
    assert {n.level_code for n in chapters} == {"chapter"}
