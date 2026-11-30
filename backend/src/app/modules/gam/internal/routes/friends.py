"""Friends (07 §D.3, 14 §3): list and code are T-read; add, rotate and remove are T-write.

``POST /v1/friends/code:rotate`` is not in 14's table: 01 says the code is "rotated on
request" and 07's tests rotate it (BUILD_03_DECISIONS_3, step 8).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.security.actor import Actor
from app.core.security.deps import user_tier
from app.modules import nfr
from app.modules.gam.internal.schemas.friends import (
    AddFriendIn,
    FriendCodeOut,
    FriendOut,
    FriendsOut,
)
from app.modules.gam.internal.services import friends as service

router = APIRouter(prefix="/v1/friends", tags=["rewards"])
_reader, _writer = user_tier("read"), user_tier("write")
Reader = Annotated[Actor, Depends(_reader)]
Writer = Annotated[Actor, Depends(_writer)]
Session = Annotated[AsyncSession, Depends(get_session)]
Now = Annotated[Clock, Depends(get_clock)]
Lang = Annotated[str | None, Header(alias="Accept-Language")]


async def _writer_id(actor: Writer) -> uuid.UUID:
    return actor.user_id


AddIdem = Annotated[
    nfr.Idem, Depends(nfr.idempotent("gam.friend.add", user=_writer_id, required=False))
]


def _lang(value: str | None) -> str:
    return "en" if (value or "").lower().startswith("en") else "bn"


@router.get("", response_model=FriendsOut)
async def list_friends(actor: Reader, session: Session, accept_language: Lang = None) -> Any:
    return await service.listing(session, actor.user_id, lang=_lang(accept_language))


@router.get("/code", response_model=FriendCodeOut)
async def get_code(actor: Reader, session: Session, clock: Now) -> Any:
    return await service.my_code(session, actor.user_id, clock.now())


@router.post("/code:rotate", response_model=FriendCodeOut)
async def rotate_code(actor: Writer, session: Session, clock: Now) -> Any:
    return await service.rotate(session, actor.user_id, clock.now())


@router.post("", status_code=201, response_model=FriendOut)
async def add_friend(body: AddFriendIn, actor: Writer, session: Session, clock: Now,
                     idem: AddIdem, accept_language: Lang = None) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    out = await service.add(session, actor.user_id, body.code, clock.now(),
                            lang=_lang(accept_language), idem=idem)  # fmt: skip
    return JSONResponse(out, status_code=201)


@router.delete("/{user_id}", status_code=204)
async def remove_friend(
    user_id: uuid.UUID, actor: Writer, session: Session, clock: Now
) -> Response:
    await service.remove(session, actor.user_id, user_id, clock.now())
    return Response(status_code=204)
