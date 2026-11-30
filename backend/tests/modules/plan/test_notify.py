"""``plan.notify`` and ``plan.push.deliver`` (07 §E: test_notify): the inbox row, push via the
fake, minors' quiet hours, adult preferences, critical bypass, UNREGISTERED, dedupe."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import plan
from app.modules.plan.internal.models import Notification
from app.modules.plan.internal.push.fake import FakePushProvider
from app.modules.plan.internal.services import preferences
from app.modules.plan.internal.services.quiet_hours import release_at
from tests.modules.plan.inbox_rig import (
    MINOR,
    deliveries,
    dhaka,
    person,
    queued_at,
    run_jobs,
    token,
    token_row,
)

pytestmark = [pytest.mark.db]
TOKEN_A, TOKEN_B = "fcm-token-a-" + "x" * 20, "fcm-token-b-" + "y" * 20


async def send(session: AsyncSession, user: object, at: object, *, key: str | None = "k1",
               critical: bool = False, category: str = "streak") -> object:  # fmt: skip
    async with session.begin():
        return await plan.notify(session, user, category, "gam.streak_at_risk",  # type: ignore[arg-type]
                                 {"days": 12}, key, critical, now=at,  # type: ignore[arg-type]
                                 deep_link="app://home")  # fmt: skip


async def test_inbox_row_push_and_dedupe(
    session: AsyncSession, fake_push: FakePushProvider
) -> None:
    noon = dhaka(12)
    user = await person(session, locale="en")
    tid = await token(session, user, TOKEN_A, noon)
    first = await send(session, user, noon)
    assert first is not None
    assert await send(session, user, noon) is None  # the same dedupe key
    async with session.begin():
        row = await session.scalar(select(Notification).where(Notification.user_id == user))
        count = await session.scalar(select(func.count()).select_from(Notification)
                                     .where(Notification.user_id == user))  # fmt: skip
    assert row is not None
    assert count == 1
    assert (row.title_bn, row.title_en) == ("আপনার ১২ দিনের ধারাবাহিকতা ঝুঁকিতে",
                                            "Your 12-day streak is at risk")  # fmt: skip
    assert await run_jobs(session, noon) == 1
    assert [(m.token, m.title, m.data["deep_link"]) for m in fake_push.sent] == [
        (TOKEN_A, "Your 12-day streak is at risk", "app://home")]  # fmt: skip
    assert await deliveries(session) == [("sent", 1)]
    assert (await token_row(session, tid)).last_used_at == noon
    assert await run_jobs(session, noon) == 0  # nothing left


async def test_minor_quiet_hours_hold_until_seven(
    session: AsyncSession, fake_push: FakePushProvider
) -> None:
    late = dhaka(23, 30)
    minor = await person(session, born=MINOR)
    await token(session, minor, TOKEN_A, late)
    # the minor turns their own quiet hours off; the 22:00–07:00 hold stays
    await preferences.update(session, minor, push_enabled=True, quiet=None, categories={},
                             now=late)  # fmt: skip
    await send(session, minor, late)
    assert await run_jobs(session, late) == 1
    assert fake_push.sent == []
    assert await queued_at(session) == [dhaka(7, days=1)]
    assert await run_jobs(session, dhaka(7, days=1)) == 1
    assert len(fake_push.sent) == 1
    await send(session, minor, late, key="urgent", critical=True)  # critical bypasses the hold
    await run_jobs(session, late)
    assert len(fake_push.sent) == 2


async def test_adult_preferences(session: AsyncSession, fake_push: FakePushProvider) -> None:
    late = dhaka(23)
    adult = await person(session)
    await token(session, adult, TOKEN_A, late)
    await send(session, adult, late, key="a")  # the default 22:00–07:00 applies to adults too
    await run_jobs(session, late)
    assert fake_push.sent == []
    await preferences.update(session, adult, push_enabled=True, quiet=None,
                             categories={"content": False}, now=late)  # fmt: skip
    await run_jobs(session, dhaka(7, days=1))  # the held one goes out at 07:00
    await send(session, adult, late, key="b")  # no quiet hours now: at once
    await send(session, adult, late, key="c", category="content")  # opted out: inbox only
    await run_jobs(session, late)
    assert len(fake_push.sent) == 2
    await preferences.update(session, adult, push_enabled=False, quiet=None, categories={},
                             now=late)  # fmt: skip
    await send(session, adult, late, key="d", category="payment")
    await run_jobs(session, late)
    assert len(fake_push.sent) == 2  # push off: nothing at all


async def test_unregistered_invalidates_and_failures_retry(
    session: AsyncSession, fake_push: FakePushProvider
) -> None:
    noon = dhaka(12)
    user = await person(session)
    dead, flaky = (
        await token(session, user, TOKEN_A, noon),
        await token(session, user, TOKEN_B, noon),
    )
    fake_push.unregistered.add(TOKEN_A)
    fake_push.failing.add(TOKEN_B)
    await send(session, user, noon)
    await run_jobs(session, noon)
    assert (await token_row(session, dead)).invalidated_at == noon
    assert sorted(await deliveries(session)) == [("pending", 1), ("token_invalid", 1)]
    assert await queued_at(session) == [noon + timedelta(minutes=1)]
    fake_push.failing.clear()
    await run_jobs(session, noon + timedelta(minutes=1))
    assert sorted(await deliveries(session)) == [("sent", 2), ("token_invalid", 1)]
    assert [m.token for m in fake_push.sent] == [TOKEN_B]
    assert (await token_row(session, flaky)).invalidated_at is None


def test_release_windows_chain() -> None:
    at = dhaka(21, 30)
    assert release_at(at, quiet=None, minor=False, critical=False) is None
    early = (dhaka(21).time(), dhaka(23).time())
    assert release_at(at, quiet=early, minor=True, critical=False) == dhaka(7, days=1)
    assert release_at(at, quiet=early, minor=False, critical=False) == dhaka(23)
    assert release_at(at, quiet=early, minor=True, critical=True) is None
