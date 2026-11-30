"""Imports under ``/v1/admin`` (06 §D.1, §D.2): Staff, SSO with MFA.

Question imports need ``content.author`` in some scope (each row is checked against it);
tree imports need ``curriculum``. Both POSTs need an ``Idempotency-Key``. These live in CMS,
like the question routes, because committing writes drafts with workflow events.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.errors import ForbiddenError
from app.core.ratelimit import enforce
from app.core.security.actor import Actor
from app.core.security.deps import admin_actor, staff_permission
from app.core.storage import Storage, get_storage
from app.modules import nfr
from app.modules.cms.internal.schemas.imports import ImportIn, TreeImportIn
from app.modules.cms.internal.services import imports

router = APIRouter(prefix="/v1/admin", tags=["admin"])
Author = Annotated[Actor, Depends(staff_permission("content.author", any_scope=True))]
Curator = Annotated[Actor, Depends(staff_permission("curriculum"))]
Session = Annotated[AsyncSession, Depends(get_session)]
Now = Annotated[Clock, Depends(get_clock)]
READ = frozenset({"content.author", "curriculum"})


async def _importer(actor: Annotated[Actor, Depends(admin_actor)]) -> Actor:
    await enforce("admin", {"user": str(actor.user_id)})
    if not actor.is_super_admin and not READ.intersection(g.permission for g in actor.grants):
        raise ForbiddenError("You do not have permission for this action")
    return actor


async def _author(actor: Author) -> uuid.UUID:
    return actor.user_id


async def _curator(actor: Curator) -> uuid.UUID:
    return actor.user_id


Importer = Annotated[Actor, Depends(_importer)]
CreateIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("cms.import.create", user=_author))]
CommitIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("cms.import.commit", user=_author))]
TreeIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("cms.tree_import.create", user=_curator))]


@router.post("/imports", status_code=202)
async def create_import(
    body: ImportIn, actor: Author, session: Session, clock: Now, idem: CreateIdem
) -> Response:
    if idem.replay is not None:
        return idem.replay
    return JSONResponse(await imports.create(session, actor, body, clock.now(), idem), 202)


@router.get("/imports/{import_id}")
async def get_import(
    import_id: uuid.UUID,
    actor: Importer,
    session: Session,
    storage: Annotated[Storage, Depends(get_storage)],
    cursor: Annotated[str | None, Query(max_length=12)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    return await imports.detail(session, actor, import_id, storage, cursor, limit)


@router.post("/imports/{import_id}:commit", status_code=202)
async def commit_import(
    import_id: uuid.UUID, actor: Author, session: Session, clock: Now, idem: CommitIdem
) -> Response:
    if idem.replay is not None:
        return idem.replay
    return JSONResponse(await imports.commit(session, actor, import_id, clock.now(), idem), 202)


@router.post("/nodes:import", status_code=202)
async def import_tree(
    body: TreeImportIn, actor: Curator, session: Session, clock: Now, idem: TreeIdem
) -> Response:
    if idem.replay is not None:
        return idem.replay
    return JSONResponse(await imports.create_tree(session, actor, body, clock.now(), idem), 202)
