"""Media over HTTP and at publish (06 §C.1 step 10, §E ``test_media``): presign limits per type,
confirm into ``question_media`` with an idempotent replay, the detail's signed list, and the
publish checks on ``media:{id}`` references and Bangla alt text."""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.errors import ValidationAppError
from app.modules.cms.internal.services import publish
from app.modules.qb.internal.models import QuestionMedia
from tests.modules.auth.conftest import uploads_storage
from tests.modules.cms.conftest import Staff, created, verified
from tests.modules.qb.conftest import MCQ, Tree, version
from tests.modules.tax.conftest import NOW, no_key
from tests.support.full_app import STAFF, STAFF_NO_GRANT, STUDENT, staff_header, student_session
from tests.support.media_files import png

pytestmark = [pytest.mark.api, pytest.mark.db]
PRESIGN = "/v1/uploads/question_media/presign"
MiB = 1024 * 1024


async def presign(api: httpx.AsyncClient, content_type: str, size: int,
                  headers: dict[str, str] | None = None) -> httpx.Response:  # fmt: skip
    return await api.get(PRESIGN, params={"content_type": content_type, "bytes": size},
                         headers=staff_header() if headers is None else headers)  # fmt: skip


async def test_presign_limits(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock
) -> None:
    for content_type, cap in (("image/png", MiB), ("image/webp", MiB),
                              ("image/svg+xml", 200 * 1024), ("audio/mpeg", 5 * MiB)):  # fmt: skip
        ok = await presign(api, content_type, cap)
        assert (ok.status_code, ok.json()["max_bytes"]) == (200, cap), ok.text
        assert ok.json()["key"].startswith(f"question_media/{clock.now():%Y/%m}/{STAFF}/")
        too_big = await presign(api, content_type, cap + 1)
        assert too_big.status_code == 422
        assert too_big.json()["error"]["details"]["max_bytes"] == cap
    assert (await presign(api, "text/html", 10)).status_code == 422
    assert (await presign(api, "image/png", 10, staff_header(STAFF_NO_GRANT))).status_code == 403
    own, _ = await student_session(session, STUDENT, clock.now())
    assert (await presign(api, "image/png", 10, own)).status_code == 401


async def test_confirm_over_http(
    api: httpx.AsyncClient, session: AsyncSession, staff: Staff, tree: Tree
) -> None:
    flow = await created(session, staff, tree)
    key = (await presign(api, "image/png", 1000)).json()["key"]
    store = uploads_storage()
    for bucket in (store.settings.s3_bucket_uploads, store.settings.s3_bucket_content):
        await store.ensure_bucket(bucket)
    await store.put_object(store.settings.s3_bucket_uploads, key, png(640, 480), "image/png")
    url = f"/v1/admin/questions/{flow.question_id}/media"
    body = {"upload_key": key, "alt_text_bn": "একটি বৃত্ত"}
    headers = staff_header() | {"Idempotency-Key": str(uuid.uuid4())}
    first = await api.post(url, json=body, headers=headers)
    assert first.status_code == 201, first.text
    out = first.json()
    assert (out["kind"], out["width"], out["height"]) == ("image", 640, 480)
    assert out["placeholder"] == f"media:{out['id']}"
    assert out["question_version_id"] == str(flow.version_id)
    assert "storage_key" not in out
    assert "X-Amz-Expires=600" in out["url"]
    again = await api.post(url, json=body, headers=headers)
    assert (again.status_code, again.json()) == (201, out)
    detail = await api.get(f"/v1/admin/questions/{flow.question_id}", headers=staff_header())
    assert [m["id"] for m in detail.json()["media"]] == [out["id"]]
    retry = staff_header() | {"Idempotency-Key": str(uuid.uuid4())}
    theirs = await api.post(url, json={"upload_key": key.replace(str(STAFF), str(uuid.uuid4()))},
                            headers=retry)  # fmt: skip
    assert theirs.status_code == 422
    other = staff_header(STAFF_NO_GRANT) | {"Idempotency-Key": str(uuid.uuid4())}
    denied = await api.post(url, json=body, headers=other)
    assert denied.status_code == 403
    gone = await api.post(f"/v1/admin/questions/{uuid.uuid4()}/media", json=body, headers=retry)
    assert gone.status_code == 404


async def test_publish_checks_media(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    media_id = uuid.uuid4()
    body = f"চিত্রটি দেখো ![বৃত্ত](media:{media_id})"
    content = {"bn": {"body": body, "options": MCQ, "explanation": "কারণ"}}
    flow = await verified(session, staff, tree, version=version(content=content))

    async def go_live() -> None:
        await publish.publish(
            session, staff.lead, flow.version_id, NOW, no_key(session, staff.lead)
        )

    with pytest.raises(ValidationAppError) as caught:
        await go_live()
    assert caught.value.code == "media_unknown"
    async with session.begin():
        session.add(QuestionMedia(id=media_id, question_version_id=flow.version_id, kind="image",
                                  storage_key="media/x/y", mime="image/png", bytes=10))  # fmt: skip
    with pytest.raises(ValidationAppError) as caught:
        await go_live()
    assert caught.value.code == "alt_text_required"
    async with session.begin():
        await session.execute(update(QuestionMedia).where(QuestionMedia.id == media_id)
                              .values(alt_text_bn="একটি বৃত্ত"))  # fmt: skip
    await go_live()
    assert (await created(session, staff, tree)).question_id != flow.question_id
