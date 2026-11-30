"""Question media (06 §E ``test_media``): SVG with ``<script>`` sanitised, the image dimension
and type checks, the stored key, and a signed URL that works and then expires."""

from __future__ import annotations

import asyncio
import re
import uuid
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.core.errors import ValidationAppError
from app.core.settings import Settings, get_settings
from app.core.storage import Storage, object_key
from app.modules import qb
from app.modules.qb.internal.render.svg_sanitize import sanitize_svg
from app.modules.qb.internal.services import media
from tests.modules.auth.conftest import CONTENT, UPLOADS
from tests.support.media_files import MP3, OGG, SVG, png, webp_lossy

OWNER = uuid.UUID("00000000-0000-7000-8000-0000000000aa")


def test_svg_is_cleaned_to_the_allow_list() -> None:
    out = sanitize_svg(SVG).decode()
    for gone in ("script", "onload", "onclick", "evil.example", "javascript", "<a", "<image",
                 "foreignObject", "style="):  # fmt: skip
        assert gone not in out, gone
    for kept in ('fill="url(#g)"', 'xlink:href="#p"', "<path", "linearGradient", "বল"):
        assert kept in out, kept
    assert out.startswith('<svg xmlns="http://www.w3.org/2000/svg"')


@pytest.mark.parametrize("data", [
    b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaa">]><svg>&a;</svg>',
    b"<svg><unclosed></svg>",
    b'<html xmlns="http://www.w3.org/1999/xhtml"/>',
    b'<svg viewBox="0 0 1 1"/>',  # no SVG namespace
])  # fmt: skip
def test_svg_refusals(data: bytes) -> None:
    with pytest.raises(ValidationAppError) as caught:
        sanitize_svg(data)
    assert caught.value.code == "invalid_upload"


@pytest.fixture
async def store() -> Storage:
    storage = Storage(Settings(_env_file=None, s3_bucket_uploads=UPLOADS,
                               s3_bucket_content=CONTENT))  # fmt: skip
    for bucket in (UPLOADS, CONTENT):
        await storage.ensure_bucket(bucket)
    return storage


async def put(store: Storage, data: bytes, ext: str, owner: uuid.UUID = OWNER) -> str:
    key = object_key("question_media", owner, ext, datetime.now(UTC))
    await store.put_object(UPLOADS, key, data, "application/octet-stream")
    return key


async def refused(store: Storage, data: bytes, ext: str, code: str = "invalid_upload") -> None:
    with pytest.raises(ValidationAppError) as caught:
        await media.prepare_media(store, await put(store, data, ext), OWNER)
    assert caught.value.code == code


@pytest.mark.db
async def test_prepare_checks_and_stores(store: Storage) -> None:
    done = await qb.prepare_media(store, await put(store, png(2000, 800), "png"), OWNER)
    assert (done.kind, done.mime, done.width, done.height) == ("image", "image/png", 2000, 800)
    assert re.fullmatch(r"media/[0-9a-f-]{36}/[0-9a-f]{16}", done.storage_key)
    assert await store.get_object(CONTENT, done.storage_key) == png(2000, 800)
    svg = await qb.prepare_media(store, await put(store, SVG, "svg"), OWNER)
    assert b"<script" not in await store.get_object(CONTENT, svg.storage_key)
    assert (svg.kind, svg.width) == ("svg", None)
    for data, ext in ((MP3, "mp3"), (OGG, "ogg"), (webp_lossy(10, 10), "webp")):
        assert (await qb.prepare_media(store, await put(store, data, ext), OWNER)).bytes == len(
            data
        )
    await refused(store, png(2001, 10), "png", "image_too_large")
    await refused(store, png(10, 10), "jpg")  # the bytes are not what the name says
    await refused(store, OGG, "mp3")
    await refused(store, b"\x89PNG" + b"\x00" * (1024 * 1024), "png")  # over 1 MB
    await refused(store, b"<svg/>" + b" " * (200 * 1024), "svg")  # over 200 KB
    with pytest.raises(ValidationAppError, match="not one of your uploads"):
        await media.prepare_media(store, await put(store, MP3, "mp3", uuid.uuid4()), OWNER)
    missing = object_key("question_media", OWNER, "png", datetime.now(UTC))
    with pytest.raises(ValidationAppError, match="cannot be used"):
        await media.prepare_media(store, missing, OWNER)


@pytest.mark.db
async def test_signed_url_works_then_expires(
    store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    done = await qb.prepare_media(store, await put(store, MP3, "mp3"), OWNER)
    url = await qb.media_url(done.storage_key, store)
    assert parse_qs(urlparse(url).query)["X-Amz-Expires"] == ["600"]
    async with httpx.AsyncClient() as http:
        assert (await http.get(url)).content == MP3
        short = get_settings().model_copy(update={"media_signed_url_ttl_s": 1})
        monkeypatch.setattr(media, "get_settings", lambda: short)
        brief = await qb.media_url(done.storage_key, store)
        await asyncio.sleep(2.1)
        assert (await http.get(brief)).status_code == 403
