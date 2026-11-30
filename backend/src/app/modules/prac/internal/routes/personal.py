"""PRAC personal routes (07 §D.2, 14 §3): mistakes, bookmark folders, bookmarks, notes and
student error reports. Reads are T-read, writes T-write. Folder creation and error reports
take an optional ``Idempotency-Key`` (14: O). Every query is scoped to the caller, so another
user's folder is 404 and their bookmarks and notes are never touched."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.pagination import DEFAULT_LIMIT, Limit
from app.core.security.actor import Actor
from app.core.security.deps import user_tier
from app.modules import nfr
from app.modules.prac.internal.schemas.personal import (
    BookmarkIn,
    BookmarkOut,
    BookmarksPage,
    ErrorReportIn,
    ErrorReportOut,
    FolderIn,
    FolderOut,
    FolderPatch,
    FoldersOut,
    MistakesPage,
    NoteIn,
    NoteOut,
)
from app.modules.prac.internal.services import mistakes_list, personal

router = APIRouter(prefix="/v1", tags=["practice"])
Reader = Annotated[Actor, Depends(user_tier("read"))]
Writer = Annotated[Actor, Depends(user_tier("write"))]
Session = Annotated[AsyncSession, Depends(get_session)]
Now = Annotated[Clock, Depends(get_clock)]
Lang = Annotated[str | None, Header(alias="Accept-Language")]
PageLimit = Annotated[Limit, Query()]


async def _writer_id(actor: Writer) -> uuid.UUID:
    return actor.user_id


FolderIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("prac.folder.create", user=_writer_id,
                                                         required=False))]  # fmt: skip
ReportIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("prac.error_report.create",
                                                         user=_writer_id, required=False))]  # fmt: skip


def _lang(value: str | None) -> str:
    return "en" if (value or "").lower().startswith("en") else "bn"


@router.get("/practice/mistakes", response_model=MistakesPage)
async def mistakes(actor: Reader, session: Session, subject_node_id: uuid.UUID | None = None,
                   cursor: str | None = None, limit: PageLimit = DEFAULT_LIMIT,
                   accept_language: Lang = None) -> Any:  # fmt: skip
    return await mistakes_list.listing(session, actor.user_id, subject_node_id, cursor, limit,
                                       _lang(accept_language))  # fmt: skip


@router.get("/practice/bookmark-folders", response_model=FoldersOut)
async def folders(actor: Reader, session: Session) -> Any:
    return await personal.list_folders(session, actor.user_id)


@router.post("/practice/bookmark-folders", status_code=201, response_model=FolderOut)
async def create_folder(body: FolderIn, actor: Writer, session: Session, clock: Now,
                        idem: FolderIdem) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    out = await personal.create_folder(session, actor.user_id, body.name, clock.now(), idem)
    return JSONResponse(out, status_code=201)


@router.patch("/practice/bookmark-folders/{folder_id}", response_model=FolderOut)
async def edit_folder(folder_id: uuid.UUID, body: FolderPatch, actor: Writer,
                      session: Session) -> Any:  # fmt: skip
    return await personal.edit_folder(session, actor.user_id, folder_id,
                                      body.model_dump(exclude_unset=True))  # fmt: skip


@router.delete("/practice/bookmark-folders/{folder_id}", status_code=204)
async def delete_folder(folder_id: uuid.UUID, actor: Writer, session: Session) -> Response:
    await personal.delete_folder(session, actor.user_id, folder_id)
    return Response(status_code=204)


@router.get("/practice/bookmarks", response_model=BookmarksPage)
async def bookmarks(actor: Reader, session: Session, folder_id: uuid.UUID | None = None,
                    cursor: str | None = None, limit: PageLimit = DEFAULT_LIMIT,
                    accept_language: Lang = None) -> Any:  # fmt: skip
    return await personal.list_bookmarks(session, actor.user_id, folder_id, cursor, limit,
                                         _lang(accept_language))  # fmt: skip


@router.put("/practice/bookmarks/{question_id}", response_model=BookmarkOut)
async def put_bookmark(question_id: uuid.UUID, body: BookmarkIn, actor: Writer, session: Session,
                       clock: Now, accept_language: Lang = None) -> Any:  # fmt: skip
    return await personal.put_bookmark(session, actor.user_id, question_id, body.folder_id,
                                       _lang(accept_language), clock.now())  # fmt: skip


@router.delete("/practice/bookmarks/{question_id}", status_code=204)
async def delete_bookmark(question_id: uuid.UUID, actor: Writer, session: Session,
                          folder_id: uuid.UUID | None = None) -> Response:  # fmt: skip
    await personal.delete_bookmark(session, actor.user_id, question_id, folder_id)
    return Response(status_code=204)


@router.put("/practice/notes/{question_id}", response_model=NoteOut)
async def put_note(question_id: uuid.UUID, body: NoteIn, actor: Writer, session: Session,
                   clock: Now) -> Any:  # fmt: skip
    return await personal.put_note(session, actor.user_id, question_id, body.body, clock.now())


@router.delete("/practice/notes/{question_id}", status_code=204)
async def delete_note(question_id: uuid.UUID, actor: Writer, session: Session) -> Response:
    await personal.delete_note(session, actor.user_id, question_id)
    return Response(status_code=204)


@router.post("/questions/{question_id}/error-reports", status_code=201,
             response_model=ErrorReportOut)  # fmt: skip
async def report_error(question_id: uuid.UUID, body: ErrorReportIn, actor: Writer,
                       session: Session, clock: Now, idem: ReportIdem) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    out = await personal.report_error(session, actor.user_id, question_id,
                                      body.question_version_id, body.kind, body.text,
                                      clock.now(), idem)  # fmt: skip
    return JSONResponse(out, status_code=201)
