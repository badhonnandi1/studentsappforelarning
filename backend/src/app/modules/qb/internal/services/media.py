"""Question media (06 §C.1 step 10, QB-02, NFR-06a): confirm an upload, sign reads, check refs.

- **Prepare** (no database): the key must be the caller's own ``question_media`` upload. The
  bytes must match the type the extension names: magic bytes, or an SVG that parses.
  - Images (png, jpeg, webp) are at most 1 MB and 2,000 px on the longer edge.
  - SVG is at most 200 KB and re-serialised through the allow-list sanitiser.
  - Audio (mp3, ogg) is at most 5 MB.
  The checked bytes are copied to ``S3_BUCKET_CONTENT`` as ``media/{uuid7}/{sha256[:16]}``.
- **Attach** inserts the ``question_media`` row in the caller's transaction.
- **Sign:** ``media_url`` returns a presigned GET valid for ``MEDIA_SIGNED_URL_TTL_S`` (600 s).
- **Publish check:** every ``media:{id}`` a version's text uses must be media of the same
  question, and images and SVGs need ``alt_text_bn`` (NFR-11 groundwork).
"""

from __future__ import annotations

import hashlib
import re
import uuid
from typing import Final

from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationAppError
from app.core.ids import uuid7
from app.core.settings import get_settings
from app.core.storage import PURPOSES, Storage, get_storage
from app.modules.qb.contracts.media import MediaKind, MediaView, PreparedMedia
from app.modules.qb.internal.models import QuestionMedia
from app.modules.qb.internal.render.svg_sanitize import sanitize_svg
from app.modules.qb.internal.repositories import media as repo
from app.shared.image_header import image_info

PURPOSE: Final = PURPOSES["question_media"]
MIME_OF: Final = {ext: mime for mime, ext in PURPOSE.content_types.items()}
KIND_OF: Final[dict[str, MediaKind]] = {
    "image/png": "image", "image/jpeg": "image", "image/webp": "image",
    "image/svg+xml": "svg", "audio/mpeg": "audio", "audio/ogg": "audio",
}  # fmt: skip
MAX_EDGE: Final = 2000
REF: Final = re.compile(r"media:([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})")


def _bad(reason: str, code: str = "invalid_upload") -> ValidationAppError:
    return ValidationAppError("The media file cannot be used", code=code,
                              details={"reason": reason})  # fmt: skip


def _mime_for(key: str, owner_id: uuid.UUID) -> str:
    parts = key.split("/")
    ext = key.rsplit(".", 1)[-1].lower()
    if len(parts) != 5 or parts[0] != PURPOSE.name or parts[3] != str(owner_id):
        raise ValidationAppError("The upload key is not one of your uploads",
                                 details={"field": "upload_key"})  # fmt: skip
    if ext not in MIME_OF:
        raise _bad("unsupported file type")
    return MIME_OF[ext]


def _audio_ok(mime: str, data: bytes) -> bool:
    if mime == "audio/ogg":
        return data.startswith(b"OggS")
    frame_sync = len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0
    return data.startswith(b"ID3") or frame_sync


def _check(mime: str, data: bytes) -> tuple[bytes, int | None, int | None]:
    """The bytes to store and the pixel size, or 422."""
    if len(data) > PURPOSE.limit(mime):
        raise _bad(f"larger than {PURPOSE.limit(mime)} bytes")
    kind = KIND_OF[mime]
    if kind == "svg":
        return sanitize_svg(data), None, None
    if kind == "audio":
        if not _audio_ok(mime, data):
            raise _bad("the file is not the audio type its name says")
        return data, None, None
    info = image_info(data)
    if info is None or info.content_type != mime:
        raise _bad("the file is not the image type its name says")
    if max(info.width, info.height) > MAX_EDGE:
        raise _bad(f"images are at most {MAX_EDGE} px on the longer edge", "image_too_large")
    return data, info.width, info.height


async def prepare_media(storage: Storage, upload_key: str, owner_id: uuid.UUID) -> PreparedMedia:
    """Check an upload and copy it to the content bucket. Runs outside any transaction."""
    mime = _mime_for(upload_key, owner_id)
    try:
        raw = await storage.get_object(storage.settings.s3_bucket_uploads, upload_key)
    except (ClientError, BotoCoreError) as exc:
        raise _bad("the upload was not found") from exc
    data, width, height = _check(mime, raw)
    key = f"media/{uuid7()}/{hashlib.sha256(data).hexdigest()[:16]}"
    await storage.put_object(storage.settings.s3_bucket_content, key, data, mime)
    return PreparedMedia(kind=KIND_OF[mime], mime=mime, storage_key=key, bytes=len(data),
                         width=width, height=height)  # fmt: skip


async def attach_media(
    session: AsyncSession, version_id: uuid.UUID, prepared: PreparedMedia, *,
    alt_text_bn: str | None, alt_text_en: str | None,
) -> MediaView:  # fmt: skip
    row = await repo.add(session, QuestionMedia(
        id=uuid7(), question_version_id=version_id, alt_text_bn=alt_text_bn,
        alt_text_en=alt_text_en, **prepared.model_dump()))  # fmt: skip
    return MediaView.model_validate(row)


async def media_of(session: AsyncSession, question_id: uuid.UUID) -> list[MediaView]:
    return [MediaView.model_validate(r) for r in await repo.of_question(session, question_id)]


async def media_url(storage_key: str, storage: Storage | None = None) -> str:
    """A presigned GET for a stored media object (10 minutes by default; CDN from B6)."""
    store = storage or get_storage()
    return await store.presign_get(store.settings.s3_bucket_content, storage_key,
                                   get_settings().media_signed_url_ttl_s)  # fmt: skip


async def check_media_refs(
    session: AsyncSession, question_id: uuid.UUID, version_id: uuid.UUID
) -> None:
    """422 ``media_unknown`` or ``alt_text_required`` when the version cannot go live."""
    used = {m for text in await repo.version_texts(session, version_id) for m in REF.findall(text)}
    if not used:
        return
    known = {str(m.id): m for m in await media_of(session, question_id)}
    if missing := sorted(used - known.keys()):
        raise ValidationAppError("The question uses media that is not attached to it",
                                 code="media_unknown", details={"media_ids": missing})  # fmt: skip
    if no_alt := sorted(i for i in used if known[i].kind != "audio"
                        and not (known[i].alt_text_bn or "").strip()):  # fmt: skip
        raise ValidationAppError("Add Bangla alt text to every image before publishing",
                                 code="alt_text_required", details={"media_ids": no_alt})  # fmt: skip
