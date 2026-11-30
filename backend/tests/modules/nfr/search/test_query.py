"""``search_questions`` (06 §E): lexical hits, misspelt Bangla through trigram, Banglish and
maths queries, the filters, one hit per version across languages, and stable pages."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationAppError
from app.core.ids import uuid7
from app.modules import nfr

NOW = datetime(2026, 11, 1, tzinfo=UTC)
ROOT, CHAPTER, OTHER = uuid7(), uuid7(), uuid7()
TENANT = uuid7()


def doc(texts: list[str], lang: str = "bn", **over: Any) -> nfr.SearchDoc:
    base: dict[str, Any] = {"entity_id": uuid7(), "lang": lang, "texts": texts,
                            "node_ids": [ROOT, CHAPTER], "question_type": "mcq_single",
                            "metadata": {"direct_node_ids": [str(CHAPTER)], "tags": ["board"]}}  # fmt: skip
    return nfr.SearchDoc(**{**base, **over})


async def put(session: AsyncSession, *docs: nfr.SearchDoc) -> list[uuid.UUID]:
    async with session.begin():
        await nfr.index_documents(session, docs, now=NOW)
    return [d.entity_id for d in docs]


async def find(
    session: AsyncSession, q: str | None, limit: int = 10, cursor: str | None = None, **f: Any
) -> nfr.SearchPage:
    async with session.begin():
        return await nfr.search_questions(session, nfr.SearchFilter(**f), q, limit=limit,
                                          cursor=cursor)  # fmt: skip


def ids(page: nfr.SearchPage) -> list[uuid.UUID]:
    return [h.entity_id for h in page.hits]


@pytest.fixture
async def bank(session: AsyncSession) -> dict[str, uuid.UUID]:
    made = await put(
        session,
        doc(["নিউটনের গতির সূত্র কী?", "বল ও ত্বরণ"]),
        doc(["আলোর প্রতিফলন", "দর্পণ"]),
        doc(["বর্গ: $x^2+2x+1$ এর মান"]),
        doc(["কেবল $x^2$"]),
        doc(
            ["রসায়ন: পর্যায় সারণি"],
            node_ids=[OTHER],
            question_type="cq",
            metadata={"direct_node_ids": [str(OTHER)], "tags": ["board"]},
        ),
    )
    return dict(zip(["newton", "light", "square", "x2", "chem"], made, strict=True))


async def test_lexical_hit_ranks_the_matching_document_first(
    session: AsyncSession, bank: dict[str, uuid.UUID]
) -> None:
    assert ids(await find(session, "সূত্র"))[0] == bank["newton"]
    assert ids(await find(session, "প্রতিফলন"))[0] == bank["light"]


async def test_misspelt_bangla_matches_through_folding_and_trigram(
    session: AsyncSession, bank: dict[str, uuid.UUID]
) -> None:
    assert ids(await find(session, "নিউটোনের সুত্র"))[0] == bank["newton"]
    assert ids(await find(session, "প্রতিফোলন"))[0] == bank["light"]


async def test_banglish_query_finds_the_bangla_question(
    session: AsyncSession, bank: dict[str, uuid.UUID]
) -> None:
    assert ids(await find(session, "nioton er sutro"))[0] == bank["newton"]
    assert ids(await find(session, "alor protifolon"))[0] == bank["light"]


async def test_maths_query_matches_equivalent_latex(
    session: AsyncSession, bank: dict[str, uuid.UUID]
) -> None:
    found = ids(await find(session, "1 + 2x + x^{2}"))
    assert found[0] == bank["square"]
    assert ids(await find(session, "$x^{2}$"))[:2] == sorted(
        [bank["square"], bank["x2"]], key=lambda i: found.index(i))  # fmt: skip


async def test_filters_nodes_type_status_tags(
    session: AsyncSession, bank: dict[str, uuid.UUID]
) -> None:
    assert set(ids(await find(session, None, node_ids=(ROOT,)))) == set(bank.values()) - {
        bank["chem"]}  # fmt: skip
    assert ids(await find(session, None, direct_node_ids=(ROOT,))) == []
    assert len(ids(await find(session, None, direct_node_ids=(CHAPTER,)))) == 4
    assert ids(await find(session, None, question_types=("cq",))) == [bank["chem"]]
    assert ids(await find(session, None, within=(OTHER,))) == [bank["chem"]]
    assert len(ids(await find(session, None, metadata_tags=("board",)))) == 5
    assert ids(await find(session, None, metadata_tags=("board", "x"))) == []
    async with session.begin():
        changed = await nfr.set_document_status(session, [bank["light"]], "retired", now=NOW)
    assert changed == 1
    assert bank["light"] not in ids(await find(session, "প্রতিফলন"))
    retired = await find(session, "প্রতিফলন", statuses=("retired",))
    assert [(h.entity_id, h.status) for h in retired.hits] == [(bank["light"], "retired")]


async def test_tenant_rows_are_hidden_from_public_and_other_tenants(
    session: AsyncSession, bank: dict[str, uuid.UUID]
) -> None:
    (private,) = await put(session, doc(["প্রতিষ্ঠানের নিজস্ব প্রশ্ন"], tenant_id=TENANT))
    assert private not in ids(await find(session, None, public=True))
    assert private not in ids(await find(session, None, tenant_ids=(uuid7(),)))
    mine = ids(await find(session, None, tenant_ids=(TENANT,)))
    assert private in mine
    assert bank["newton"] in mine


async def test_both_languages_of_a_version_are_one_hit(session: AsyncSession) -> None:
    version = uuid7()
    await put(session, doc(["নিউটনের সূত্র"], entity_id=version),
              doc(["Newton's law"], lang="en", entity_id=version))  # fmt: skip
    page = await find(session, "Newton সূত্র")
    assert ids(page) == [version]
    assert page.hits[0].lang == "bn"
    assert (await find(session, "Newton", lang="en")).hits[0].lang == "en"


async def test_reindex_replaces_the_row(session: AsyncSession) -> None:
    version = uuid7()
    await put(session, doc(["পুরনো লেখা"], entity_id=version))
    await put(session, doc(["নতুন লেখা"], entity_id=version))
    assert ids(await find(session, "পুরনো")) == []
    assert ids(await find(session, "নতুন")) == [version]


async def test_pages_are_stable_and_complete(session: AsyncSession) -> None:
    made = await put(session, *(doc([f"তড়িৎ প্রশ্ন {n}"]) for n in range(7)))
    full = ids(await find(session, "তড়িৎ", limit=20))
    seen, cursor = [], None
    while True:
        page = await find(session, "তড়িৎ", limit=3, cursor=cursor)
        seen += ids(page)
        if (cursor := page.next_cursor) is None:
            break
    assert seen == full
    assert set(seen) == set(made)
    newest = await find(session, None, limit=3)
    assert len(newest.hits) == 3
    assert newest.next_cursor is not None


async def test_bad_cursor_is_422(session: AsyncSession) -> None:
    with pytest.raises(ValidationAppError):
        await find(session, "x", cursor="%%%")
