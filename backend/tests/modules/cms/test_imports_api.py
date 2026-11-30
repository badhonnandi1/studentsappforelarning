"""Imports over HTTP: staff-only upload purposes, a 202 with an idempotent replay, the detail
page and its permission, and a commit refused before validation (06 §D.1, §D.2)."""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from tests.modules.auth.conftest import uploads_storage
from tests.support.full_app import STAFF, STAFF_NO_GRANT, STUDENT, staff_header, student_session
from tests.support.import_files import csv_bytes

pytestmark = [pytest.mark.api, pytest.mark.db]
PRESIGN = "/v1/uploads/{}/presign"
CSV: dict[str, str | int] = {"content_type": "text/csv", "bytes": 1000}


async def test_staff_upload_purposes(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock
) -> None:
    own, _ = await student_session(session, STUDENT, clock.now())
    for purpose in ("import_file", "tree_import"):
        url = PRESIGN.format(purpose)
        response = await api.get(url, params=CSV, headers=staff_header())
        assert response.status_code == 200, response.text
        assert response.json()["key"].startswith(f"{purpose}/{clock.now():%Y/%m}/{STAFF}/")
        assert (await api.get(url, params=CSV, headers=staff_header(STAFF_NO_GRANT))
                ).status_code == 403  # fmt: skip
        assert (await api.get(url, params=CSV, headers=own)).status_code == 401
    big: dict[str, str | int] = {"content_type": "text/csv", "bytes": 6 * 1024 * 1024}
    assert (await api.get(PRESIGN.format("tree_import"), params=big,
                          headers=staff_header())).status_code == 422  # fmt: skip


async def test_import_over_http(api: httpx.AsyncClient) -> None:
    store = uploads_storage()
    await store.ensure_bucket(store.settings.s3_bucket_uploads)
    signed = await api.get(PRESIGN.format("import_file"), params=CSV, headers=staff_header())
    key = signed.json()["key"]
    await store.put_object(store.settings.s3_bucket_uploads, key, csv_bytes(), "text/csv")
    body = {"kind": "csv", "upload_key": key, "source_rights": "own"}
    headers = staff_header() | {"Idempotency-Key": str(uuid.uuid4())}
    first = await api.post("/v1/admin/imports", json=body, headers=headers)
    assert first.status_code == 202, first.text
    assert first.json()["status"] == "validating"
    again = await api.post("/v1/admin/imports", json=body, headers=headers)
    assert (again.status_code, again.json()) == (202, first.json())
    url = f"/v1/admin/imports/{first.json()['import_id']}"
    detail = await api.get(url, headers=staff_header())
    assert detail.status_code == 200, detail.text
    assert (detail.json()["status"], detail.json()["report_url"]) == ("validating", None)
    assert (await api.get(url, headers=staff_header(STAFF_NO_GRANT))).status_code == 403
    commit = await api.post(
        f"{url}:commit", headers=staff_header() | {"Idempotency-Key": str(uuid.uuid4())}
    )
    assert (commit.status_code, commit.json()["error"]["code"]) == (409, "not_validated")
    missing = await api.post("/v1/admin/imports", json=body, headers=staff_header())
    assert missing.status_code == 422
