"""AUTH's leaderboard reads for GAM (07 §C.3): first name and institution only, visibility
defaulting to visible, and the batch enrolment read."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules import auth
from app.modules.auth.internal.models import PrivacySetting
from tests.modules.gam.boards_rig import make_world, pupil

pytestmark = [pytest.mark.db]


async def test_board_profiles_opt_outs_and_enrolments(session: AsyncSession) -> None:
    world = await make_world(session)
    a = await pupil(session, world, "Ana")
    b = await pupil(session, world, "Bob", district=None, school=False)
    async with session.begin():
        session.add(
            PrivacySetting(user_id=b.user, leaderboard_visible=False, opt_out_by="guardian")
        )
    async with session.begin():
        en = await auth.get_board_profiles(session, [a.user, b.user, uuid7()], lang="en")
        bn = await auth.get_board_profiles(session, [a.user])
        assert await auth.get_board_profiles(session, []) == {}
        opted = await auth.get_board_opt_outs(session)
        found = await auth.get_enrolments(session, [a.enrolment, uuid7()])
        assert await auth.get_enrolments(session, []) == {}
    assert set(en) == {a.user, b.user}
    assert (en[a.user].first_name, en[a.user].institution_name, en[a.user].district_id,
            en[a.user].visible) == ("Ana", "Dhaka College", 1, True)  # fmt: skip
    assert (en[b.user].institution_name, en[b.user].district_id, en[b.user].visible) == (
        None,
        None,
        False,
    )
    assert bn[a.user].institution_name == "ঢাকা কলেজ"
    assert opted == {b.user}
    assert set(found) == {a.enrolment}
    assert found[a.enrolment].track_id == world.track
