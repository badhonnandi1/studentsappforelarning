"""QB fixtures: an author row, a small curriculum, and payload builders for each type."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security.actor import Actor
from app.modules.qb.contracts.authoring import QuestionIn
from app.modules.qb.contracts.versions import CreatedVersion
from app.modules.qb.internal.services import authoring
from tests.modules.tax.conftest import add, curator, make_track
from tests.support.users import make_user

__all__ = ["curator"]
EN_BODY = {"body": "What is force?", "options": [{"label": x, "text": "option"}
                                                for x in ("ka", "kha", "ga", "gha")]}  # fmt: skip
MCQ = [{"label": label, "text": f"বিকল্প {label}"} for label in ("ka", "kha", "ga", "gha")]


@dataclass
class Tree:
    version_id: uuid.UUID
    subject: uuid.UUID
    chapter: uuid.UUID


@pytest.fixture
async def author(session: AsyncSession) -> uuid.UUID:
    async with session.begin():
        return (await make_user(session)).id


@pytest.fixture
async def tree(session: AsyncSession, curator: Actor) -> Tree:
    built = await make_track(session, curator)
    subject = await add(session, curator, built.version_id, "phy", "subject")
    chapter = await add(session, curator, built.version_id, "phy.motion", "chapter", subject)
    return Tree(built.version_id, subject, chapter)


def version(qtype: str = "mcq_single", **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "answer_key": {"correct": ["ga"]},
        "content": {"bn": {"body": "বল কী?", "options": MCQ, "explanation": "কারণ"}},
    }
    if qtype == "cq":
        base = {"answer_key": {}, "marks": 10, "content": {"bn": {"body": "উদ্দীপক"}},
                "subparts": parts(1, 2, 3, 4)}  # fmt: skip
    elif qtype == "numeric":
        base = {"answer_key": {"value": "9.8", "tolerance_abs": "0.1"},
                "content": {"bn": {"body": "g = ?"}}}  # fmt: skip
    return {**base, **over}


def parts(*marks: int) -> list[dict[str, Any]]:
    return [
        {"label": "কখগঘ"[i], "ordinal": i + 1, "marks": m, "prompt_bn": f"প্রশ্ন {i + 1}",
         "model_answer_bn": "উত্তর",
         "rubric": [{"ordinal": 1, "description_bn": "ধাপ", "marks": m}]}
        for i, m in enumerate(marks)
    ]  # fmt: skip


def question(tree: Tree, qtype: str = "mcq_single", **over: Any) -> QuestionIn:
    body = {"type": qtype, "source_rights": "own", "node_ids": [tree.chapter],
            "primary_node_id": tree.chapter, "version": version(qtype)}  # fmt: skip
    return QuestionIn.model_validate({**body, **over})


async def create(
    session: AsyncSession, author: uuid.UUID, tree: Tree, qtype: str = "mcq_single", **over: Any
) -> CreatedVersion:
    async with session.begin():
        return await authoring.create_question(session, author, question(tree, qtype, **over))


async def release(session: AsyncSession, version_id: uuid.UUID, *, piped: bool = True) -> None:
    """Publish a version the way CMS will (step 6); ``piped`` also marks it rendered and indexed."""
    done = ", render_status = 'done', index_status = 'done'" if piped else ""
    async with session.begin():
        await session.execute(text(f"UPDATE qbank.question_versions SET status = 'published', "  # noqa: S608
                                   f"published_at = now(){done} WHERE id = :v"), {"v": version_id})  # fmt: skip
