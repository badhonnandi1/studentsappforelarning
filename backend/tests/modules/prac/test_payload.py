"""``QuestionPayload`` (07 §C.3, OFF-01/02): no answer key in either mode, lite mode sends media
handles instead of signed URLs, and a 10-question lite payload stays within 30 KB compressed."""

from __future__ import annotations

import json
import uuid
import zlib

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules.qb.internal.models import QuestionMedia
from app.modules.qb.internal.render import render_job
from tests.modules.prac.conftest import Bank, live, start

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]
LONG = "বল ও গতি $F = ma$ " * 20  # a realistic board-question length


async def _rendered(session: AsyncSession, bank: Bank, n: int) -> list[uuid.UUID]:
    out = []
    options = [{"label": x, "text": f"বিকল্প $x_{i}$ {LONG[:40]}"}
               for i, x in enumerate(("ka", "kha", "ga", "gha"))]  # fmt: skip
    for _ in range(n):
        _, v = await live(session, bank, content={"bn": {"body": LONG, "options": options,
                                                         "explanation": LONG}})  # fmt: skip
        async with session.begin():
            assert await render_job.render_version(session, v) == "done"
        out.append(v)
    return out


async def _with_image(session: AsyncSession, version_id: uuid.UUID) -> uuid.UUID:
    async with session.begin():
        m = QuestionMedia(id=uuid7(), question_version_id=version_id, kind="image",
                          storage_key=f"media/{uuid7()}/0123456789abcdef", mime="image/png",
                          bytes=2048, alt_text_bn="চিত্র")  # fmt: skip
        session.add(m)
    return m.id


@pytest.mark.parametrize("mode", ["learn", "test"])
async def test_no_key_or_explanation_in_either_mode(
    session: AsyncSession, bank: Bank, mode: str
) -> None:
    await _rendered(session, bank, 5)
    out = await start(session, bank, "chapter", node_id=str(bank.free), mode=mode)
    text = json.dumps(out, default=str)
    for leaked in ("answer_key", "correct", "explanation", "model_answer", "rubric"):
        assert leaked not in text
    item = out["items"][0]
    assert "<" in item["body_html"]
    assert [o["label"] for o in item["options"]] == ["ka", "kha", "ga", "gha"]


async def test_lite_mode_sends_media_refs_not_urls(session: AsyncSession, bank: Bank) -> None:
    made = await _rendered(session, bank, 5)
    media_id = await _with_image(session, made[0])
    lite = await start(session, bank, "chapter", node_id=str(bank.free), lite=True)
    media = [m for i in lite["items"] for m in i["media"]]
    assert media == [{"kind": "image", "alt": "চিত্র", "media_ref": f"media:{media_id}"}]
    full = await start(session, bank, "chapter", node_id=str(bank.free))
    (signed,) = [m for i in full["items"] for m in i["media"]]
    assert signed["url"].startswith("http")
    assert "media_ref" not in signed


async def test_ten_question_lite_payload_is_within_30kb(session: AsyncSession, bank: Bank) -> None:
    await _rendered(session, bank, 10)
    out = await start(session, bank, "chapter", node_id=str(bank.free), lite=True, count=10)
    assert len(out["items"]) == 10
    size = len(zlib.compress(json.dumps(out["items"], default=str).encode()))
    assert size <= 30_000, size
