"""Push tokens (07 §D.5): stored encrypted, found by SHA-256 (a token is a long random
string, so an unkeyed hash is enough to find it and reveals nothing)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.core.security.crypto import encrypt_field
from app.core.security.hashing import sha256
from app.modules import nfr
from app.modules.plan.internal.repositories import push

TOKEN_CONTEXT = "notify.push_tokens.token"  # noqa: S105  (an encryption context)


async def register(
    session: AsyncSession, user_id: uuid.UUID, token: str, device_session_id: uuid.UUID | None,
    now: datetime, idem: nfr.Idem,
) -> object:  # fmt: skip
    async with session.begin():
        token_id = await push.upsert_token(session, user_id, token_hash=sha256(token),
                                           token_enc=encrypt_field(token, TOKEN_CONTEXT),
                                           device_session_id=device_session_id, now=now)  # fmt: skip
        return await idem.record(201, {"id": str(token_id)}, token_id)


async def remove(session: AsyncSession, user_id: uuid.UUID, token_id: uuid.UUID) -> None:
    async with session.begin():
        if not await push.delete_token(session, user_id, token_id):
            raise NotFoundError("Push token not found", code="push_token_not_found")
