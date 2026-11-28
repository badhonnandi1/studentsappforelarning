"""Load tracks, levels and syllabus trees from ``seed/curriculum/*.yaml`` (06 §B.3; rerunnable).

    uv run python -m scripts.seed_curriculum [--seed-dir seed/curriculum]

Each file has ``tracks:``; a track has the ``POST /v1/admin/tracks`` fields plus ``versions:``
(``year``, ``status``, nested ``nodes``). A node is ``{k, bn, en, free?, c: [children]}``; its
``stable_key`` is the dotted path of ``k``s and its level comes from its depth. Trees load
through the tree import (idempotent, all-or-nothing), so a rerun only applies changes. Any error
rolls the whole load back.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import dispose_engine, init_engine, sessionmaker
from app.core.ids import uuid7
from app.core.settings import get_settings
from app.modules.tax.internal.models import SyllabusVersion, Track, TrackLevel
from app.modules.tax.internal.repositories import tracks
from app.modules.tax.internal.schemas.admin import TrackIn
from app.modules.tax.internal.services import tree_import
from app.modules.tax.internal.services.tree import bump

SEED_DIR = Path(__file__).resolve().parent.parent / "seed" / "curriculum"
TRACK_FIELDS = ("kind", "name_bn", "name_en", "icon", "sort", "bilingual_required")


class SeedError(ValueError):
    pass


def flatten(
    nodes: list[dict[str, Any]], levels: dict[int, str], parent: str | None = None, depth: int = 1
) -> Iterator[dict[str, Any]]:
    for index, node in enumerate(nodes, start=1):
        key = node["k"] if parent is None else f"{parent}.{node['k']}"
        yield {
            "stable_key": key,
            "parent_key": parent,
            "level_code": levels.get(depth, f"missing_level_{depth}"),
            "name_bn": node["bn"],
            "name_en": node["en"],
            "sort": index * 10,
            "is_free": bool(node.get("free", False)),
        }
        yield from flatten(node.get("c", []), levels, key, depth + 1)


async def upsert_track(session: AsyncSession, spec: TrackIn) -> Track:
    track = await tracks.track_by_code(session, spec.code)
    if track is None:
        track = Track(id=uuid7(), code=spec.code, is_active=True)
        session.add(track)
    for name in TRACK_FIELDS:
        setattr(track, name, getattr(spec, name))
    await session.flush()
    wanted = [(lv.depth, lv.level_code, lv.name_bn, lv.name_en) for lv in spec.levels]
    current = [(lv.depth, lv.level_code, lv.name_bn, lv.name_en)
               for lv in await tracks.levels(session, track.id)]  # fmt: skip
    if wanted != current:
        if current and await tracks.levels_in_use(session, track.id):
            raise SeedError(f"{spec.code}: levels changed but nodes already use them")
        rows = [TrackLevel(track_id=track.id, **lv.model_dump()) for lv in spec.levels]
        await tracks.replace_levels(session, track.id, rows)
    return track


async def seed_versions(
    session: AsyncSession, track: Track, spec: TrackIn, versions: list[dict[str, Any]],
    now: datetime,
) -> list[str]:  # fmt: skip
    levels = {lv.depth: lv.level_code for lv in spec.levels}
    lines = []
    for item in versions:
        version = await tracks.version_for_year(session, track.id, int(item["year"]))
        if version is None:
            version = SyllabusVersion(id=uuid7(), track_id=track.id, year=int(item["year"]),
                                      status="draft", updated_at=now)  # fmt: skip
            session.add(version)
            await session.flush()
        rows = list(flatten(item.get("nodes", []), levels))
        result = await tree_import.apply_rows(session, version, rows, now)
        if result.errors:
            raise SeedError(f"{track.code} {version.year}: {result.errors[:5]}")
        status = item.get("status", "draft")
        if status != version.status:
            version.status = status
            version.published_at = version.published_at or (now if status == "active" else None)
            version.updated_at = bump(version.updated_at, now)
        lines.append(f"{track.code} {version.year} {status}: +{result.created} "
                     f"~{result.updated} ={result.unchanged}")  # fmt: skip
    return lines


def load_specs(seed_dir: Path) -> list[tuple[TrackIn, list[dict[str, Any]]]]:
    specs = []
    for path in sorted(seed_dir.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for raw in data.get("tracks", []):
            versions = raw.pop("versions", [])
            try:
                specs.append((TrackIn.model_validate(raw), versions))
            except ValueError as exc:
                raise SeedError(f"{path.name} {raw.get('code')}: {exc}") from exc
    return specs


async def seed(session: AsyncSession, seed_dir: Path, now: datetime) -> list[str]:
    specs = load_specs(seed_dir)
    lines: list[str] = []
    async with session.begin():
        for spec, versions in specs:
            track = await upsert_track(session, spec)
            lines += await seed_versions(session, track, spec, versions, now)
    return lines


async def main(seed_dir: Path) -> None:
    init_engine(get_settings(), "worker")
    try:
        async with sessionmaker()() as session:
            for line in await seed(session, seed_dir, datetime.now(UTC)):
                print(line)
    finally:
        await dispose_engine()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed-dir", type=Path, default=SEED_DIR)
    asyncio.run(main(parser.parse_args().seed_dir))
