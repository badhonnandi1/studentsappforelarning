"""Home (07 §D.1, PRAC-01), papers and concept notes: the path states, the "tomorrow" ranking,
the countdown, the paper listing and the concept-note access rule."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError
from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules.prac.internal.services import home, papers
from app.modules.qb.internal.models import ConceptNote, PaperTrack
from app.modules.tax.internal.models import TrackExamDate
from app.shared.dhaka_date import dhaka_date
from tests.modules.pay.conftest import make_product
from tests.modules.prac.conftest import NOW, Bank, actor_for, answer, body, live, make_paper, start
from tests.modules.tax.conftest import make_track
from tests.support.users import make_user

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]


async def test_home_path_tomorrow_countdown_and_rewards(session: AsyncSession, bank: Bank) -> None:
    me = actor_for(bank.student)
    got = await home.home(session, me, None, NOW)
    assert got["enrolment"]["enrolment_id"] == bank.enrolment
    assert [(s["node_id"], s["state"], s["progress_pct"]) for s in got["path"]] == [
        (bank.free, "current", 0), (bank.paid, "locked", 0)]  # fmt: skip
    assert got["tomorrow"] == {"kind": "next_topic", "node_id": bank.free, "count": 10}
    assert (got["mistakes_open"], got["countdown"], got["banners"]) == (0, None, [])
    assert got["rewards"]["xp_total"] == 0
    exam = date(NOW.year + 1, 2, 15)
    async with session.begin():
        session.add(TrackExamDate(id=uuid7(), track_id=bank.track_id, exam_year=NOW.year + 1,
                                  starts_on=exam))  # fmt: skip
    for _ in range(5):
        await live(session, bank)
    out = await start(session, bank, "chapter", node_id=str(bank.free))
    await answer(session, out["session_id"], body(out["items"][0]["question_version_id"], "ka"),
                 user=bank.student)  # fmt: skip
    got = await home.home(session, me, bank.enrolment, NOW)
    assert got["tomorrow"] == {"kind": "review_mistakes", "node_id": bank.subject, "count": 1}
    assert (got["mistakes_open"], got["rewards"]["xp_total"]) == (1, 2)
    assert got["countdown"] == {"exam_name": "ট্র্যাক", "days": (exam - dhaka_date(NOW)).days}


async def test_home_needs_the_learners_own_enrolment(session: AsyncSession, bank: Bank) -> None:
    async with session.begin():
        stranger = (await make_user(session)).id
    for who, enrolment in ((stranger, None), (stranger, bank.enrolment)):
        with pytest.raises(NotFoundError) as err:
            await home.home(session, actor_for(who), enrolment, NOW)
        assert err.value.code == "enrolment_not_found"


async def test_papers_list_filters_pages_and_hides_drafts(
    session: AsyncSession, bank: Bank, curator: Actor
) -> None:
    other = (await make_track(session, curator)).track_id
    _, v = await live(session, bank)
    old = await make_paper(session, bank, [v], year=2022)
    new = await make_paper(session, bank, [v, v], year=2024, board_code=None)
    await make_paper(session, bank, [v], status="draft")
    await make_paper(session, bank, [v], tenant_id=uuid7())
    elsewhere = await make_paper(session, bank, [v], year=2023)
    async with session.begin():  # tracked for another track only
        await session.execute(delete(PaperTrack).where(PaperTrack.paper_id == elsewhere))
        session.add(PaperTrack(paper_id=elsewhere, track_id=other))
    first = await papers.browse(session, lang="en", cursor=None, limit=1, track_id=bank.track_id)
    assert [p["paper_id"] for p in first["items"]] == [new]
    assert (first["items"][0]["title"], first["items"][0]["question_count"]) == ("Board", 2)
    rest = await papers.browse(session, lang="bn", cursor=first["next_cursor"], limit=5,
                               track_id=bank.track_id)  # fmt: skip
    assert ([p["paper_id"] for p in rest["items"]], rest["next_cursor"]) == ([old], None)
    assert rest["items"][0]["title"] == "বোর্ড"
    only = await papers.browse(session, lang="bn", cursor=None, limit=5, year=2023)
    assert [p["paper_id"] for p in only["items"]] == [elsewhere]
    detail = await papers.detail(session, new, lang="bn")
    assert (detail["question_count"], detail["kind"], detail["track_ids"]) == (
        2, "board", [bank.track_id])  # fmt: skip
    assert "items" not in detail
    with pytest.raises(NotFoundError):
        await papers.detail(session, uuid7(), lang="bn")


async def test_concept_note_needs_node_access(session: AsyncSession, bank: Bank) -> None:
    async with session.begin():
        notes = [ConceptNote(id=uuid7(), node_id=node, title_bn="ধারণা", title_en="Idea", body="b",
                             rendered_html="<p>b</p>", status=status, created_by=bank.author)
                 for node, status in ((bank.free, "published"), (bank.paid, "published"),
                                      (bank.free, "draft"))]  # fmt: skip
        session.add_all(notes)
        ids = [n.id for n in notes]
    me = actor_for(bank.student)
    got = await papers.concept_note(session, me, ids[0], NOW, lang="en")
    assert (got["title"], got["html"], got["node_id"]) == ("Idea", "<p>b</p>", bank.free)
    offer = await make_product(session, ("track", bank.track_id, None))
    with pytest.raises(ForbiddenError) as err:
        await papers.concept_note(session, me, ids[1], NOW, lang="bn")
    assert err.value.details == {"upgrade": [str(offer)]}
    with pytest.raises(NotFoundError):
        await papers.concept_note(session, me, ids[2], NOW, lang="bn")
