"""Curriculum admin under ``/v1/admin`` (06 §D.1, 14 §3.5): Staff ``curriculum``, T-admin.

POSTs need an ``Idempotency-Key``. ``PATCH /nodes/{id}`` honours ``If-Match`` (the node ETag
from any admin node response). ``GET /tracks`` and ``GET /syllabus-versions/{id}/tree`` show
drafts and inactive nodes to staff, so the public reads stay cacheable and auth-free.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Path, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.errors import NotFoundError
from app.core.security.actor import Actor
from app.core.security.deps import staff_permission
from app.modules import nfr
from app.modules.tax.contracts.dto import SyllabusVersionDTO
from app.modules.tax.internal.repositories import nodes as nodes_repo
from app.modules.tax.internal.repositories import tracks as tracks_repo
from app.modules.tax.internal.schemas.admin import (
    ExamDateIn,
    NodeIn,
    NodePatch,
    TrackIn,
    TrackPatch,
    VersionIn,
    VersionPatch,
    Year,
)
from app.modules.tax.internal.services import catalog, tree

router = APIRouter(prefix="/v1/admin", tags=["admin"])
curriculum = staff_permission("curriculum")
Curator = Annotated[Actor, Depends(curriculum)]
Session = Annotated[AsyncSession, Depends(get_session)]
Now = Annotated[Clock, Depends(get_clock)]


async def curator_id(actor: Curator) -> uuid.UUID:
    return actor.user_id


TrackIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("tax.track.create", user=curator_id))]
VersionIdem = Annotated[
    nfr.Idem, Depends(nfr.idempotent("tax.syllabus_version.create", user=curator_id))
]
NodeIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("tax.node.create", user=curator_id))]


@router.get("/tracks")
async def list_tracks(_: Curator, session: Session) -> dict[str, Any]:
    """Every track, active or not, with all its versions (drafts included)."""
    items = []
    for track in await tracks_repo.list_tracks(session, None, include_inactive=True):
        versions = await tracks_repo.versions(session, track.id)
        out = catalog.track_out(track, list(await tracks_repo.levels(session, track.id)))
        out["versions"] = [SyllabusVersionDTO.model_validate(v).model_dump() for v in versions]
        items.append(out)
    await session.commit()
    return {"items": items}


@router.post("/tracks", status_code=201)
async def create_track(
    body: TrackIn, actor: Curator, session: Session, clock: Now, idem: TrackIdem
) -> Response:
    if idem.replay is not None:
        return idem.replay
    return JSONResponse(await catalog.create_track(session, actor, body, clock.now(), idem), 201)


@router.patch("/tracks/{track_id}")
async def update_track(
    track_id: uuid.UUID, body: TrackPatch, actor: Curator, session: Session, clock: Now
) -> dict[str, Any]:
    return await catalog.update_track(session, actor, track_id, body, clock.now())


@router.put("/tracks/{track_id}/exam-dates/{year}")
async def put_exam_date(
    track_id: uuid.UUID,
    year: Annotated[Year, Path()],
    body: ExamDateIn,
    actor: Curator,
    session: Session,
    clock: Now,
) -> dict[str, Any]:
    return await catalog.put_exam_date(session, actor, track_id, year, body, clock.now())


@router.post("/syllabus-versions", status_code=201)
async def create_version(
    body: VersionIn, actor: Curator, session: Session, clock: Now, idem: VersionIdem
) -> Response:
    if idem.replay is not None:
        return idem.replay
    out = await catalog.create_version(session, actor, body, clock.now(), idem)
    return JSONResponse(out, 201)


@router.patch("/syllabus-versions/{version_id}")
async def update_version(
    version_id: uuid.UUID, body: VersionPatch, actor: Curator, session: Session, clock: Now
) -> dict[str, Any]:
    return await catalog.update_version(session, actor, version_id, body, clock.now())


@router.get("/syllabus-versions/{version_id}/tree")
async def version_tree(_: Curator, session: Session, version_id: uuid.UUID) -> dict[str, Any]:
    version = await tracks_repo.get_version(session, version_id)
    if version is None:
        raise NotFoundError("Syllabus version not found")
    rows = await nodes_repo.in_version(session, version_id)
    await session.commit()
    return {
        "version": SyllabusVersionDTO.model_validate(version).model_dump(mode="json"),
        "nodes": [tree.node_out(row) for row in rows],
    }


@router.post("/nodes", status_code=201)
async def create_node(
    body: NodeIn, actor: Curator, session: Session, clock: Now, idem: NodeIdem
) -> Response:
    if idem.replay is not None:
        return idem.replay
    out = await tree.create_node(session, actor, body, clock.now(), idem)
    return JSONResponse(out, 201, headers={"ETag": out["etag"]})


@router.patch("/nodes/{node_id}")
async def update_node(
    node_id: uuid.UUID,
    body: NodePatch,
    actor: Curator,
    session: Session,
    clock: Now,
    if_match: Annotated[str | None, Header()] = None,
) -> Response:
    out, etag = await tree.update_node(session, actor, node_id, body, if_match, clock.now())
    return JSONResponse(out, headers={"ETag": etag})
