"""Seed the dev question bank: 200 questions of all 10 types, published through the real CMS
workflow (06 §C.1 step 11).

    uv run python -m scripts.seed_curriculum && uv run python -m scripts.seed_bank

Runs only when ``APP_ENV`` is ``local`` or ``test``. It uses the SSC 2028 Physics chapters from
the curriculum seed. Four dev staff users (an author, two reviewers and a publisher, each with
a real role grant) take every item through create → submit → blind verification → publish, so
the normal events fire. The worker then renders and indexes them, after which they are
selectable. A rerun tops the bank up to 200: items already tagged ``dev-bank`` are skipped,
in order. An item that failed halfway stays as it is and is counted.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, date, datetime
from typing import Final

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import dispose_engine, init_engine, sessionmaker
from app.core.ids import uuid7
from app.core.redis import close_redis, init_redis
from app.core.security.actor import Actor, Grant
from app.core.security.crypto import init_crypto
from app.core.security.hashing import keyed_hash
from app.core.settings import Settings, get_settings
from app.modules import nfr
from app.modules.auth.internal.models import RoleGrant
from app.modules.auth.internal.permissions import ROLE_PERMISSIONS
from app.modules.auth.internal.repositories import identities as identities_repo
from app.modules.auth.internal.repositories import users as users_repo
from app.modules.auth.internal.services import accounts
from app.modules.cms.internal.repositories import assignments
from app.modules.cms.internal.schemas.workflow import SubmitIn, VerifyIn
from app.modules.cms.internal.services import publish, questions, verify
from app.modules.qb.contracts.authoring import QuestionIn
from app.modules.qb.internal.models import QuestionVersion
from app.modules.tax.internal.models import SyllabusVersion, TaxonomyNode, Track
from scripts import dev_bank
from scripts.seed_dev import require_dev

TRACK, YEAR, SUBJECT = "ssc", 2028, "science.physics."
STAFF: Final = (
    ("bank.author@example.com", "content_author"),
    ("bank.reviewer1@example.com", "reviewer"),
    ("bank.reviewer2@example.com", "reviewer"),
    ("bank.publisher@example.com", "super_admin"),
)
PUBLISHER: Final = ("content.read", "content.publish")


class BankStaff:
    def __init__(self, actors: list[Actor]) -> None:
        self.author, self.reviewers, self.publisher = actors[0], actors[1:3], actors[3]


def _actor(user_id: uuid.UUID, perms: tuple[str, ...]) -> Actor:
    return Actor(user_id=user_id, session_id=uuid7(), roles=frozenset({"staff"}),
                 audience="admin", sso=True, amr=("mfa",),
                 grants=tuple(Grant(p) for p in perms))  # fmt: skip


async def staff(session: AsyncSession, now: datetime) -> BankStaff:
    actors = []
    async with session.begin():
        for email, role in STAFF:
            user = await identities_repo.user_by_email(session, keyed_hash(email, "email"))
            if user is None:
                user = await accounts.create_user(session, dob=date(1995, 1, 1), now=now,
                                                  display_name=email.split("@")[0],
                                                  verified_email=email)  # fmt: skip
            if role not in await users_repo.active_roles(session, user.id):
                session.add(RoleGrant(id=uuid7(), user_id=user.id, role_code=role, granted_at=now))
                await session.flush()
            perms = PUBLISHER if role == "super_admin" else ROLE_PERMISSIONS[role]
            actors.append(_actor(user.id, perms))
    return BankStaff(actors)


async def chapters(session: AsyncSession) -> list[uuid.UUID]:
    stmt = (select(TaxonomyNode.id).join(SyllabusVersion,
                                         SyllabusVersion.id == TaxonomyNode.syllabus_version_id)
            .join(Track, Track.id == SyllabusVersion.track_id)
            .where(Track.code == TRACK, SyllabusVersion.year == YEAR,
                   TaxonomyNode.level_code == "chapter",
                   TaxonomyNode.stable_key.startswith(SUBJECT))
            .order_by(TaxonomyNode.stable_key))  # fmt: skip
    async with session.begin():
        found = list((await session.scalars(stmt)).all())
    if not found:
        raise RuntimeError("No SSC 2028 Physics chapters: run scripts.seed_curriculum first")
    return found


async def seeded_count(session: AsyncSession) -> int:
    stmt = select(func.count(func.distinct(QuestionVersion.question_id))).where(
        QuestionVersion.tags.contains([dev_bank.TAG])
    )
    async with session.begin():
        return int(await session.scalar(stmt) or 0)  # fmt: skip


def _idem(session: AsyncSession, who: Actor) -> nfr.Idem:
    return nfr.Idem(session, who.user_id, None, "POST", "seed_bank", b"")


async def _verifier(session: AsyncSession, team: BankStaff, question_id: uuid.UUID) -> Actor:
    async with session.begin():
        (row, *_) = await assignments.open_for(session, question_id, ("verify", "tiebreak"))
    return next((r for r in team.reviewers if r.user_id == row.assignee_id), team.reviewers[0])


async def publish_one(
    session: AsyncSession, team: BankStaff, item: QuestionIn, now: datetime
) -> uuid.UUID:
    """One item from create to published; returns the published version id."""
    author = team.author
    out = await questions.create(session, author, item, now, _idem(session, author))
    qid, vid = uuid.UUID(out["question_id"]), uuid.UUID(out["question_version_id"])
    await publish.submit(session, author, qid, SubmitIn(question_version_id=vid, note=None), now,
                         _idem(session, author))  # fmt: skip
    entered = VerifyIn(entered_key=dev_bank.entered_key(item))
    result = "awaiting_confirmation"
    while result == "awaiting_confirmation":  # written types need two confirmations
        who = await _verifier(session, team, qid)
        result = (await verify.verify(session, who, vid, entered, now, _idem(session, who)))[
            "result"]  # fmt: skip
    if result != "verified":
        raise RuntimeError(f"{item.type} item was not verified: {result}")
    await publish.publish(session, team.publisher, vid, now, _idem(session, team.publisher))
    return vid


async def seed(session: AsyncSession, settings: Settings, now: datetime) -> list[uuid.UUID]:
    """Publish the missing bank items; returns the version ids published by this run."""
    require_dev(settings)
    team = await staff(session, now)
    todo = dev_bank.items(await chapters(session))[await seeded_count(session) :]
    return [await publish_one(session, team, item, now) for item in todo]


async def main() -> None:
    settings = get_settings()
    require_dev(settings)
    init_engine(settings, "worker")
    init_redis(settings.redis_url)
    await init_crypto(settings)
    try:
        async with sessionmaker()() as session:
            done = await seed(session, settings, datetime.now(UTC))
    finally:
        await dispose_engine()
        await close_redis()
    print(f"published {len(done)} dev bank questions; the worker renders and indexes them")


if __name__ == "__main__":
    asyncio.run(main())
