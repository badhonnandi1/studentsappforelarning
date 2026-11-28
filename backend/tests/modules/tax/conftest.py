"""TAX fixtures: a staff curator, a no-key ``Idem`` and a small track builder."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules import nfr
from app.modules.tax.internal.schemas.admin import LevelIn, NodeIn, TrackIn, VersionIn
from app.modules.tax.internal.services import catalog, tree

NOW = datetime.now(UTC).replace(hour=4, minute=0, second=0, microsecond=0)  # partitions start today
LEVELS = ("subject", "chapter", "topic")


@pytest.fixture
def clock() -> FrozenClock:
    """Real time: API tests use staff tokens minted now (services get ``NOW`` explicitly)."""
    return FrozenClock(datetime.now(UTC))


@pytest.fixture
def curator() -> Actor:
    return Actor(user_id=uuid7(), session_id=uuid7(), roles=frozenset({"content_lead"}),
                 audience="admin", sso=True, amr=("mfa",))  # fmt: skip


def no_key(session: AsyncSession, actor: Actor) -> nfr.Idem:
    return nfr.Idem(session, actor.user_id, None, "POST", "test", b"")


@dataclass
class Built:
    track_id: uuid.UUID
    version_id: uuid.UUID


async def make_track(
    session: AsyncSession, actor: Actor, *, code: str | None = None, year: int = 2028,
    levels: tuple[str, ...] = LEVELS,
) -> Built:  # fmt: skip
    body = TrackIn(
        code=code or f"t-{uuid.uuid4().hex[:10]}", kind="academic", name_bn="ট্র্যাক",
        name_en="Track", levels=[LevelIn(depth=i, level_code=c, name_bn=c, name_en=c)
                                 for i, c in enumerate(levels, start=1)],
    )  # fmt: skip
    track = await catalog.create_track(session, actor, body, NOW, no_key(session, actor))
    track_id = uuid.UUID(track["id"])
    version = await catalog.create_version(
        session, actor, VersionIn(track_id=track_id, year=year), NOW, no_key(session, actor)
    )
    return Built(track_id, uuid.UUID(version["id"]))


async def add(
    session: AsyncSession, actor: Actor, version_id: uuid.UUID, key: str, level: str,
    parent: uuid.UUID | None = None, *, sort: int = 0,
) -> uuid.UUID:  # fmt: skip
    body = NodeIn(syllabus_version_id=version_id, parent_id=parent, level_code=level,
                  stable_key=key, name_bn=key, name_en=key, sort=sort)  # fmt: skip
    out = await tree.create_node(session, actor, body, NOW, no_key(session, actor))
    return uuid.UUID(out["id"])
