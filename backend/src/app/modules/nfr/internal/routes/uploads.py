"""``GET /v1/uploads/{purpose}/presign``: a presigned S3 POST for a direct upload (05 §D).

Files never pass through the API (R-32). The POST policy caps the size and pins the type.
Staff purposes (06 §D.2: ``import_file``, ``tree_import``, ``question_media``) need an admin (SSO with MFA) token
holding the purpose's permission in any scope; the other purposes take a user token.
"""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.core.clock import Clock, get_clock
from app.core.errors import ForbiddenError, ValidationAppError
from app.core.ratelimit import enforce
from app.core.security.actor import Actor
from app.core.security.deps import admin_actor, current_actor
from app.core.storage import PURPOSES, Storage, get_storage
from app.modules.nfr.internal.schemas.config import PresignOut

router = APIRouter(prefix="/v1/uploads", tags=["uploads"])
ENABLED = frozenset({"profile_photo"})  # later builds add theirs
STAFF = {"import_file": "content.author", "tree_import": "curriculum",
         "question_media": "content.author"}  # fmt: skip


async def uploader(
    purpose: str, request: Request, clock: Annotated[Clock, Depends(get_clock)]
) -> Actor:
    if purpose not in STAFF:
        actor = await current_actor(request, clock)
        await enforce("upload", {"user": str(actor.user_id)})
        return actor
    actor = await admin_actor(request, clock)
    await enforce("admin", {"user": str(actor.user_id)})
    needed = STAFF[purpose]
    if not actor.is_super_admin and all(g.permission != needed for g in actor.grants):
        raise ForbiddenError("You do not have permission for this upload")
    return actor


@router.get("/{purpose}/presign", response_model=PresignOut)
async def presign(
    purpose: str,
    content_type: Annotated[str, Query(max_length=100)],
    size: Annotated[int, Query(alias="bytes", ge=1)],
    actor: Annotated[Actor, Depends(uploader)],
    storage: Annotated[Storage, Depends(get_storage)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> PresignOut:
    spec = PURPOSES.get(purpose)
    if spec is None or (purpose not in ENABLED and purpose not in STAFF):
        raise ValidationAppError("Unknown upload purpose", details={"field": "purpose"})
    if size > (cap := spec.limit(content_type)):
        raise ValidationAppError("The file is too large", details={"max_bytes": cap})
    now = clock.now()
    signed = await storage.presign_upload(purpose, actor.user_id, content_type, now)
    return PresignOut(
        upload_url=signed.url,
        fields=signed.fields,
        key=signed.key,
        expires_at=now + timedelta(seconds=signed.expires_in),
        max_bytes=signed.max_bytes,
    )
