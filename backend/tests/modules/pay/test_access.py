"""``check_entitlement`` and grants (07 §C.3, PAY-02): free nodes by ancestry, scope coverage,
beneficiaries, revoke, shorten, expiry, and the 30 s cache being dropped on change."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationAppError
from app.core.ids import uuid7
from app.modules import pay
from app.modules.auth.internal.models import TrackEnrolment
from app.modules.nfr.internal.models import OutboxEvent
from app.modules.pay.internal.models import EntitlementEvent
from app.modules.tax.internal.models import TrackExamDate
from app.shared.dhaka_date import DHAKA
from tests.modules.pay.conftest import NOW, Tree, make_product
from tests.support.users import make_user

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]


def node(i: uuid.UUID) -> pay.AccessScope:
    return pay.AccessScope(type="node", id=i)


async def allowed(session: AsyncSession, user: uuid.UUID, scope: pay.AccessScope) -> str:
    async with session.begin():
        decision = await pay.check_entitlement(session, user, scope, NOW)
    return decision.reason


async def give(
    session: AsyncSession, user: uuid.UUID, product: uuid.UUID, **kw: object
) -> uuid.UUID:
    async with session.begin():
        row = await pay.grant(session, user_id=user, product_id=product, source="admin",
                              source_ref=None, now=NOW, **kw)  # type: ignore[arg-type]  # fmt: skip
    await pay.invalidate_access(user)
    return row.id


async def test_free_nodes_open_through_their_ancestors(
    session: AsyncSession, tree: Tree, student: uuid.UUID
) -> None:
    assert await allowed(session, student, node(tree.free_chapter)) == "free"
    assert await allowed(session, student, node(tree.free_topic)) == "free"
    assert await allowed(session, student, node(tree.topic)) == "not_entitled"
    assert await allowed(session, student, node(uuid.uuid4())) == "not_entitled"


@pytest.mark.parametrize("scope", ["all", "track", "syllabus_version", "node"])
async def test_each_grant_scope_covers_the_topic(
    session: AsyncSession, tree: Tree, student: uuid.UUID, scope: str
) -> None:
    target = {"all": None, "track": tree.track_id, "syllabus_version": tree.version_id,
              "node": tree.chapter}[scope]  # fmt: skip
    await give(session, student, await make_product(session, (scope, target, None)))
    assert await allowed(session, student, node(tree.topic)) == "entitled"
    version = pay.AccessScope(type="syllabus_version", id=tree.version_id)
    assert (await allowed(session, student, version) == "entitled") == (scope != "node")


async def test_features_and_exams_are_granted_by_name(
    session: AsyncSession, tree: Tree, student: uuid.UUID
) -> None:
    exam = uuid.uuid4()
    await give(session, student, await make_product(session, ("feature", None, "ai_messages"),
                                                    ("exam", exam, None)))  # fmt: skip
    ai = pay.AccessScope(type="feature", feature="ai_messages")
    photos = pay.AccessScope(type="feature", feature="photo_solves")
    assert await allowed(session, student, ai) == "entitled"
    assert await allowed(session, student, photos) == "not_entitled"
    assert await allowed(session, student, pay.AccessScope(type="exam", id=exam)) == "entitled"
    assert await allowed(session, student, node(tree.topic)) == "not_entitled"


async def test_a_gift_opens_for_the_beneficiary_only(
    session: AsyncSession, tree: Tree, student: uuid.UUID
) -> None:
    async with session.begin():
        child = (await make_user(session)).id
    await give(session, student, await make_product(session, ("all", None, None)),
               beneficiary_user_id=child)  # fmt: skip
    assert await allowed(session, child, node(tree.topic)) == "entitled"
    assert await allowed(session, student, node(tree.topic)) == "not_entitled"


async def test_revoke_shorten_and_expiry(
    session: AsyncSession, tree: Tree, student: uuid.UUID, app_redis: Redis
) -> None:
    product = await make_product(session, ("track", tree.track_id, None))
    first = await give(session, student, product)
    assert await allowed(session, student, node(tree.topic)) == "entitled"  # now cached
    async with session.begin():
        await pay.revoke(session, first, now=NOW, actor_id=None, reason="refund")
        await pay.revoke(session, first, now=NOW, actor_id=None, reason="again")  # no-op
    await pay.invalidate_access(student)
    assert await allowed(session, student, node(tree.topic)) == "not_entitled"
    second = await give(session, student, product, starts_at=NOW - timedelta(days=1))
    async with session.begin():
        with pytest.raises(ValidationAppError):
            await pay.shorten(session, second, NOW + timedelta(days=90), now=NOW, actor_id=None,
                              reason=None)  # fmt: skip
    async with session.begin():
        await pay.shorten(session, second, NOW - timedelta(hours=1), now=NOW, actor_id=None,
                          reason="ended early")  # fmt: skip
    await app_redis.flushdb()
    assert await allowed(session, student, node(tree.topic)) == "not_entitled"
    async with session.begin():
        kinds = (
            await session.scalars(
                select(EntitlementEvent.kind).order_by(EntitlementEvent.created_at)
            )
        ).all()
        events = await session.scalar(
            select(func.count())
            .select_from(OutboxEvent)
            .where(OutboxEvent.event_type == "entitlement.changed")
        )
    assert sorted(kinds) == ["granted", "granted", "revoked", "shortened"]
    assert events == 4  # fmt: skip


async def test_until_exam_needs_an_enrolment_and_a_date(
    session: AsyncSession, tree: Tree, student: uuid.UUID
) -> None:
    product = await make_product(session, ("track", tree.track_id, None),
                                 validity_kind="until_exam", validity_days=None,
                                 until_exam_track_id=tree.track_id)  # fmt: skip
    async with session.begin():
        with pytest.raises(ValidationAppError) as err:
            await pay.grant(session, user_id=student, product_id=product, source="admin",
                            source_ref=None, now=NOW)  # fmt: skip
    assert err.value.code == "exam_date_unknown"
    async with session.begin():
        session.add(TrackEnrolment(id=uuid7(), user_id=student, track_id=tree.track_id,
                                   syllabus_version_id=tree.version_id, exam_year=NOW.year + 1,
                                   version_lang="bn"))  # fmt: skip
        session.add(TrackExamDate(id=uuid7(), track_id=tree.track_id, exam_year=NOW.year + 1,
                                  starts_on=date(NOW.year + 1, 2, 15)))  # fmt: skip
    async with session.begin():
        row = await pay.grant(session, user_id=student, product_id=product, source="admin",
                              source_ref=None, now=NOW)  # fmt: skip
    assert row.ends_at == datetime(NOW.year + 1, 2, 16, tzinfo=DHAKA)  # end of the first exam day
