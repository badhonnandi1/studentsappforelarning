"""Authoring (06 §B.4, §C.4): create with v1, cross-field validation, new versions."""

from __future__ import annotations

import unicodedata
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.qb.contracts.authoring import VersionIn
from app.modules.qb.internal.models import Question
from app.modules.qb.internal.repositories import questions as repo
from app.modules.qb.internal.services import authoring, validation
from tests.modules.qb.conftest import MCQ, Tree, create, parts, version

EN = {"body": "What is force?", "options": [{**o, "text": "option"} for o in MCQ]}


async def _publish(session: AsyncSession, version_id: uuid.UUID) -> None:
    async with session.begin():
        await session.execute(text("UPDATE qbank.question_versions SET status = 'published' "
                                   "WHERE id = :v"), {"v": version_id})  # fmt: skip


def _locs(err: AppError) -> list[object]:
    return [f["loc"] for f in (err.details or {})["fields"]]


async def _error(session: AsyncSession, author: uuid.UUID, tree: Tree, qtype: str,
                 **over: object) -> AppError:  # fmt: skip
    with pytest.raises(AppError) as caught:
        await create(session, author, tree, qtype, **over)
    return caught.value


async def test_create_both_languages_nfc_and_mapping(
    session: AsyncSession, author: uuid.UUID, tree: Tree
) -> None:
    raw = "ব\u09c7\u09beধ"
    bn = {"body": raw, "options": MCQ}  # ে + া composes to ো under NFC
    out = await create(session, author, tree, version=version(content={"bn": bn, "en": EN}),
                       node_ids=[tree.chapter, tree.subject])  # fmt: skip
    async with session.begin():
        question = await session.get(Question, out.question_id)
        content = await repo.content_of(session, out.question_version_id)
        mapping = await repo.node_map(session, out.question_id)
        row = await repo.get_version(session, out.question_version_id)
    assert question is not None
    assert question.current_version_id == out.question_version_id
    assert (out.version_no, out.status, question.status) == (1, "draft", "draft")
    assert [c.lang for c in content] == ["bn", "en"]
    assert row is not None
    assert row.answer_key == {"type": "mcq_single", "correct": ["ga"]}  # stored canonical
    assert content[0].body == unicodedata.normalize("NFC", raw) != raw
    assert len(content[0].content_sha256) == 32
    assert {(m.node_id, m.is_primary) for m in mapping} == {(tree.chapter, True),
                                                             (tree.subject, False)}  # fmt: skip


@pytest.mark.parametrize("marks", [(2, 3, 5), (1, 2, 3, 4)])
async def test_cq_with_three_and_four_parts(
    session: AsyncSession, author: uuid.UUID, tree: Tree, marks: tuple[int, ...]
) -> None:
    body = version("cq", marks=sum(marks), subparts=parts(*marks))
    out = await create(session, author, tree, "cq", version=body)
    async with session.begin():
        stored = await repo.subparts_of(session, out.question_version_id)
    assert [(p.ordinal, int(p.marks), len(r)) for p, r in stored] == [
        (i + 1, m, 1) for i, m in enumerate(marks)
    ]


async def test_rubric_sum_warns_in_draft_and_blocks_submit() -> None:
    bad = parts(4, 6)
    bad[0]["rubric"][0]["marks"] = 3
    body = VersionIn.model_validate(version("cq", subparts=bad))
    draft = validation.check("cq", body)
    assert not draft.errors
    assert draft.warnings[0]["loc"] == ["version", "subparts", 0, "rubric"]
    assert validation.check("cq", body, for_submit=True).errors == draft.warnings
    both = validation.check("mcq_single", VersionIn.model_validate(version()), bilingual=True)
    assert both.errors[0]["loc"] == ["version", "content"]


@pytest.mark.parametrize(
    ("qtype", "over", "loc"),
    [
        ("mcq_single", {"answer_key": {"correct": ["nga"]}}, ["version", "answer_key", "correct"]),
        ("mcq_single", {"answer_key": {"value": 1}}, ["version", "answer_key", "correct"]),
        ("mcq_single", {"content": {"bn": {"body": "x", "options": MCQ[:1]}}},
         ["version", "content", "bn", "options"]),
        ("mcq_single", {"content": {"bn": {"body": "x", "options": MCQ}, "en": {"body": "y",
                                                       "options": MCQ[:3]}}},
         ["version", "content"]),
        ("numeric", {"content": {"bn": {"body": "x", "options": MCQ}}},
         ["version", "content", "bn", "options"]),
        ("cq", {"subparts": parts(4, 4)}, ["version", "marks"]),
        ("cq", {"subparts": []}, ["version", "subparts"]),
        ("numeric", {"subparts": parts(1)}, ["version", "subparts"]),
    ],
)  # fmt: skip
async def test_cross_field_errors(
    session: AsyncSession, author: uuid.UUID, tree: Tree, qtype: str, over: dict[str, object],
    loc: list[object],
) -> None:  # fmt: skip
    err = await _error(session, author, tree, qtype, version=version(qtype, **over))
    assert err.status_code == 422
    assert loc in _locs(err)


async def test_matching_needs_columns_and_a_full_bijection(
    session: AsyncSession, author: uuid.UUID, tree: Tree
) -> None:
    options = [{"label": "a", "text": "x", "column": "left"},
               {"label": "b", "text": "y", "column": "left"},
               {"label": "1", "text": "p", "column": "right"},
               {"label": "2", "text": "q", "column": "right"}]  # fmt: skip
    good = version(answer_key={"pairs": {"a": "2", "b": "1"}},
                   content={"bn": {"body": "মিলাও", "options": options}})  # fmt: skip
    assert (await create(session, author, tree, "matching", version=good)).version_no == 1
    bad = {**good, "answer_key": {"pairs": {"a": "2", "c": "1"}}}
    err = await _error(session, author, tree, "matching", version=bad)
    assert ["version", "answer_key", "pairs"] in _locs(err)


async def test_references_are_checked(session: AsyncSession, author: uuid.UUID, tree: Tree) -> None:
    missing = await _error(session, author, tree, "mcq_single", node_ids=[uuid.uuid4()])
    assert missing.status_code == 422  # the primary node is not in node_ids
    unknown = uuid.uuid4()
    missing = await _error(session, author, tree, "mcq_single", node_ids=[unknown],
                           primary_node_id=unknown)  # fmt: skip
    assert (missing.status_code, missing.details) == (404, {"node_ids": [str(unknown)]})
    board = await _error(session, author, tree, "mcq_single",
                         version=version(source={"board": "atlantis"}))  # fmt: skip
    assert board.details == {"field": "version.source.board"}


async def test_new_version_copies_forward_and_numbers_increase(
    session: AsyncSession, author: uuid.UUID, tree: Tree
) -> None:
    v1 = await create(session, author, tree, "cq")
    async with session.begin():
        with pytest.raises(AppError) as caught:
            await authoring.new_version(session, v1.question_id, author, None)
    assert caught.value.code == "open_version_exists"
    await _publish(session, v1.question_version_id)
    async with session.begin():
        v2 = await authoring.new_version(session, v1.question_id, author, None)
        old = await repo.subparts_of(session, v1.question_version_id)
        new = await repo.subparts_of(session, v2.question_version_id)
        row = await repo.get_version(session, v2.question_version_id)
    assert row is not None
    assert row.supersedes_id == v1.question_version_id
    assert (v2.version_no, row.status) == (2, "draft")
    assert [(p.label, p.marks, [r.marks for r in rs]) for p, rs in old] == [
        (p.label, p.marks, [r.marks for r in rs]) for p, rs in new
    ]
    await _publish_and_bump(session, v1.question_id, v2.question_version_id, author)


async def _publish_and_bump(
    session: AsyncSession, question_id: uuid.UUID, v2: uuid.UUID, author: uuid.UUID
) -> None:
    async with session.begin():
        await session.execute(text("UPDATE qbank.question_versions SET status = 'retired' "
                                   "WHERE question_id = :q AND status = 'published'"),
                              {"q": question_id})  # fmt: skip
    await _publish(session, v2)
    body = VersionIn.model_validate(version("cq", marks=6, subparts=parts(1, 2, 3)))
    async with session.begin():
        v3 = await authoring.new_version(session, question_id, author, body)
        row = await repo.get_version(session, v3.question_version_id)
    assert row is not None
    assert (v3.version_no, row.supersedes_id) == (3, v2)
