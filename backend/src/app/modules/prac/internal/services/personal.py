"""Bookmarks, folders and notes (PRAC-06, 07 §D.2), and the error-report hand-off to CMS.

- A question can be bookmarked or noted only once it was served to or answered by the
  learner. Otherwise it is 404, so a question id never reveals a stem the learner has no
  access to.
- Folders: at most 50 per user (01), names unique per user. Deleting a folder deletes its
  bookmarks; the question's unfiled bookmark, if any, stays.
- ``PUT`` a bookmark is idempotent. ``DELETE`` removes it from that folder (or the unfiled
  bucket), and is 204 even when there was nothing to remove.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.pagination import time_id_after, time_id_cursor
from app.modules import cms, qb
from app.modules.prac.internal.models import Bookmark, BookmarkFolder
from app.modules.prac.internal.repositories import personal as repo

MAX_FOLDERS = 50


def folder_view(row: BookmarkFolder) -> dict[str, Any]:
    return {"id": row.id, "name": row.name, "sort": row.sort, "created_at": row.created_at}


async def _seen(session: AsyncSession, user_id: uuid.UUID, question_id: uuid.UUID) -> None:
    if not await repo.seen(session, user_id, question_id):
        raise NotFoundError("Question not found", code="question_not_found")


async def _folder(
    session: AsyncSession, user_id: uuid.UUID, folder_id: uuid.UUID, *, lock: bool = False
) -> BookmarkFolder:
    row = await repo.folder(session, user_id, folder_id, lock=lock)
    if row is None:
        raise NotFoundError("Folder not found", code="folder_not_found")
    return row


async def _name_free(
    session: AsyncSession, user_id: uuid.UUID, name: str, but: uuid.UUID | None = None
) -> None:
    if await repo.name_taken(session, user_id, name, but):
        raise ConflictError("You already have a folder with this name", code="folder_exists")


async def list_folders(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    async with session.begin():
        return {"items": [folder_view(f) for f in await repo.folders(session, user_id)]}


async def create_folder(
    session: AsyncSession, user_id: uuid.UUID, name: str, now: datetime, idem: Any
) -> Any:
    async with session.begin():
        await repo.lock_user(session, user_id)
        if await repo.folder_count(session, user_id) >= MAX_FOLDERS:
            raise ValidationAppError("You can have at most 50 folders", code="folder_limit")
        await _name_free(session, user_id, name)
        row = BookmarkFolder(user_id=user_id, name=name, created_at=now)
        session.add(row)
        await session.flush()
        return await idem.record(201, folder_view(row), row.id)


async def edit_folder(
    session: AsyncSession, user_id: uuid.UUID, folder_id: uuid.UUID, changes: dict[str, Any]
) -> dict[str, Any]:
    async with session.begin():
        await repo.lock_user(session, user_id)
        row = await _folder(session, user_id, folder_id, lock=True)
        if "name" in changes:
            await _name_free(session, user_id, changes["name"], but=row.id)
            row.name = changes["name"]
        if "sort" in changes:
            row.sort = changes["sort"]
        await session.flush()
        return folder_view(row)


async def delete_folder(session: AsyncSession, user_id: uuid.UUID, folder_id: uuid.UUID) -> None:
    async with session.begin():
        await session.delete(await _folder(session, user_id, folder_id, lock=True))


def _bookmark_view(row: Bookmark, snippet: str | None) -> dict[str, Any]:
    return {"question_id": row.question_id, "folder_id": row.folder_id,
            "created_at": row.created_at, "snippet": snippet}  # fmt: skip


async def put_bookmark(
    session: AsyncSession, user_id: uuid.UUID, question_id: uuid.UUID,
    folder_id: uuid.UUID | None, lang: str, now: datetime,
) -> dict[str, Any]:  # fmt: skip
    async with session.begin():
        await _seen(session, user_id, question_id)
        if folder_id is not None:
            await _folder(session, user_id, folder_id)
        row = await repo.add_bookmark(session, user_id, question_id, folder_id, now)
        return _bookmark_view(row, (await _snippets(session, [question_id], lang)).get(question_id))


async def delete_bookmark(
    session: AsyncSession, user_id: uuid.UUID, question_id: uuid.UUID, folder_id: uuid.UUID | None
) -> None:
    async with session.begin():
        await repo.drop_bookmark(session, user_id, question_id, folder_id)


async def _snippets(
    session: AsyncSession, question_ids: list[uuid.UUID], lang: str
) -> dict[uuid.UUID, str | None]:
    rows = await qb.current_rows(session, question_ids)
    return {q: ((r.snippet_en if lang == "en" else None) or r.snippet_bn) for q, r in rows.items()}


async def list_bookmarks(
    session: AsyncSession, user_id: uuid.UUID, folder_id: uuid.UUID | None, cursor: str | None,
    limit: int, lang: str,
) -> dict[str, Any]:  # fmt: skip
    async with session.begin():
        if folder_id is not None:
            await _folder(session, user_id, folder_id)
        rows = await repo.bookmarks(session, user_id, folder_id, time_id_after(cursor), limit + 1)
        more, rows = len(rows) > limit, rows[:limit]
        snippets = await _snippets(session, list({r.question_id for r in rows}), lang)
    last = rows[-1] if more else None
    return {"items": [_bookmark_view(r, snippets.get(r.question_id)) for r in rows],
            "next_cursor": time_id_cursor(last.created_at, last.id) if last else None}  # fmt: skip


async def put_note(
    session: AsyncSession, user_id: uuid.UUID, question_id: uuid.UUID, body: str, now: datetime
) -> dict[str, Any]:
    async with session.begin():
        await _seen(session, user_id, question_id)
        row = await repo.save_note(session, user_id, question_id, body, now)
        return {"question_id": row.question_id, "body": row.body, "updated_at": row.updated_at}


async def delete_note(session: AsyncSession, user_id: uuid.UUID, question_id: uuid.UUID) -> None:
    async with session.begin():
        await repo.drop_note(session, user_id, question_id)


async def report_error(
    session: AsyncSession, user_id: uuid.UUID, question_id: uuid.UUID,
    question_version_id: uuid.UUID, kind: str, text: str | None, now: datetime, idem: Any,
) -> Any:  # fmt: skip
    async with session.begin():
        state = await qb.version_state(session, question_version_id)
        if state is None or state.question_id != question_id:
            raise NotFoundError("Question not found", code="question_not_found")
        report = await cms.create_error_report(session, reporter_user_id=user_id,
                                               question_version_id=question_version_id,
                                               kind=kind, text=text, now=now)  # fmt: skip
        body = {"report_id": report["id"], "status": report["status"]}
        return await idem.record(201, body, uuid.UUID(report["id"]))
