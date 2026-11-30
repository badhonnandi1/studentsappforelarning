"""Admin question search (06 §D.2, §E): the list of every status, metadata filters, ranked
search over indexed versions, and results kept inside the caller's ``content.read`` scope."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationAppError
from app.core.ids import uuid7
from app.modules import qb, tax
from app.modules.cms.internal.schemas.search import SearchParams
from app.modules.cms.internal.services import publish, search
from app.modules.qb.internal.models import Question
from tests.modules.cms.conftest import AUTHOR, Flow, Staff, actor, created, verified
from tests.modules.qb.conftest import Tree, version
from tests.modules.tax.conftest import NOW, no_key

CONTENT = {"bn": {"body": "নিউটনের গতির সূত্র $F=ma$", "options": [
    {"label": label, "text": label} for label in ("ka", "kha", "ga", "gha")],
    "explanation": "কারণ"}}  # fmt: skip


async def find(session: AsyncSession, who: Any, **params: Any) -> dict[str, Any]:
    return await search.search(session, who, SearchParams(**params))


def qids(page: dict[str, Any]) -> list[str]:
    return [item["question_id"] for item in page["items"]]


async def published(session: AsyncSession, staff: Staff, tree: Tree) -> Flow:
    flow = await verified(session, staff, tree, version=version(content=CONTENT, tags=["board"],
                                                                difficulty_author=4))  # fmt: skip
    await publish.publish(session, staff.lead, flow.version_id, NOW, no_key(session, staff.lead))
    async with session.begin():
        await qb.reindex_question(session, flow.question_id, NOW)
    return flow


@pytest.fixture
async def bank(session: AsyncSession, staff: Staff, tree: Tree) -> dict[str, Flow]:
    draft = await created(session, staff, tree, version=version(tags=["draft-tag"]))
    live = await published(session, staff, tree)
    async with session.begin():  # newest first: the published question was touched last
        for flow, at in ((draft, NOW - timedelta(hours=1)), (live, NOW)):
            await session.execute(update(Question).where(Question.id == flow.question_id)
                                  .values(updated_at=at))  # fmt: skip
    return {"draft": draft, "live": live}


async def test_list_shows_every_status_newest_first_with_filters(
    session: AsyncSession, staff: Staff, tree: Tree, bank: dict[str, Flow]
) -> None:
    draft, live = str(bank["draft"].question_id), str(bank["live"].question_id)
    page = await find(session, staff.author)
    assert qids(page) == [live, draft]
    item = page["items"][0]
    assert (item["status"], item["type"], item["difficulty"]) == ("published", "mcq_single", 4)
    assert item["nodes"] == [{"id": str(tree.chapter), "name_bn": item["nodes"][0]["name_bn"],
                              "name_en": item["nodes"][0]["name_en"], "is_primary": True}]  # fmt: skip
    assert item["snippet_bn"].startswith("নিউটনের")
    assert "score" not in item
    assert qids(await find(session, staff.author, status="draft")) == [draft]
    assert qids(await find(session, staff.author, tags=["board"])) == [live]
    assert qids(await find(session, staff.author, difficulty_min=4)) == [live]
    assert qids(await find(session, staff.author, node_id=tree.subject)) == [live, draft]
    assert qids(await find(session, staff.author, node_id=tree.subject,
                           include_descendants=False)) == []  # fmt: skip
    assert qids(await find(session, staff.author, rights="unknown")) == []
    assert qids(await find(session, staff.author, author_id=staff.author.user_id)) == [live, draft]
    assert qids(await find(session, staff.author, has_explanation=False)) == []
    assert qids(await find(session, staff.author, lang="en")) == []


async def test_list_pages_with_a_keyset_cursor(
    session: AsyncSession, staff: Staff, bank: dict[str, Flow]
) -> None:
    first = await find(session, staff.author, limit=1)
    assert first["next_cursor"] is not None
    second = await find(session, staff.author, limit=1, cursor=first["next_cursor"])
    assert qids(first) + qids(second) == [str(bank["live"].question_id),
                                          str(bank["draft"].question_id)]  # fmt: skip
    assert second["next_cursor"] is None


async def test_q_ranks_indexed_versions_and_applies_filters(
    session: AsyncSession, staff: Staff, tree: Tree, bank: dict[str, Flow]
) -> None:
    live = str(bank["live"].question_id)
    for q in ("সূত্র", "nioton er sutro", "নিউটোনের সুত্র", "F = m a"):
        page = await find(session, staff.author, q=q)
        assert qids(page) == [live], q
        assert page["items"][0]["score"] > 0
    assert qids(await find(session, staff.author, q="সূত্র", status="draft")) == []
    assert qids(await find(session, staff.author, q="সূত্র", status="published")) == [live]
    assert qids(await find(session, staff.author, q="সূত্র", tags=["board"])) == [live]
    assert qids(await find(session, staff.author, q="সূত্র", tags=["other"])) == []
    assert qids(await find(session, staff.author, q="সূত্র", node_id=tree.subject)) == [live]
    assert qids(await find(session, staff.author, q="সূত্র", node_id=tree.subject,
                           include_descendants=False)) == []  # fmt: skip
    assert qids(await find(session, staff.author, q="সূত্র", difficulty_max=3)) == []
    assert qids(await find(session, staff.author, q="সূত্র", has_explanation=True)) == [live]


async def test_results_stay_inside_the_read_scope(
    session: AsyncSession, staff: Staff, tree: Tree, bank: dict[str, Flow]
) -> None:
    both = {str(f.question_id) for f in bank.values()}
    subject = actor(uuid7(), ("content.read",), ("subject", tree.subject))
    assert set(qids(await find(session, subject))) == both
    assert qids(await find(session, subject, q="সূত্র")) == [str(bank["live"].question_id)]
    elsewhere = actor(uuid7(), ("content.read",), ("subject", uuid7()))
    assert qids(await find(session, elsewhere)) == []
    assert qids(await find(session, elsewhere, q="সূত্র")) == []
    async with session.begin():
        syllabus = await tax.get_syllabus_version(session, tree.version_id)
    assert syllabus is not None
    track = actor(uuid7(), ("content.read",), ("track", syllabus.track_id))
    assert set(qids(await find(session, track))) == both
    assert qids(await find(session, track, q="সূত্র")) == [str(bank["live"].question_id)]
    other_track = actor(uuid7(), ("content.read",), ("track", uuid7()))
    assert qids(await find(session, other_track)) == []
    tenant = actor(uuid7(), ("content.read",), ("tenant", uuid7()))
    assert qids(await find(session, tenant)) == []
    author_only = actor(uuid7(), AUTHOR[1:])
    assert qids(await find(session, author_only)) == []


async def test_bad_cursor_is_422(session: AsyncSession, staff: Staff) -> None:
    with pytest.raises(ValidationAppError):
        await find(session, staff.author, q="x", cursor="%%%")
