"""Public curriculum reads (06 §D.1): tracks, versions, trees, nodes and exam dates.

Only ``active`` versions are public. Responses carry an ETag and ``public, max-age=300``.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.errors import NotFoundError
from app.core.ratelimit import client_ip, rate_limit
from app.modules.tax.internal.repositories import tracks as repo
from app.modules.tax.internal.routes.http_cache import cached
from app.modules.tax.internal.schemas.public import (
    ExamDateOut,
    ExamDatesOut,
    NodeDetailOut,
    NodeOut,
    TrackOut,
    TracksOut,
    TreeOut,
    TreeVersionOut,
    VersionOut,
    VersionsOut,
)
from app.modules.tax.internal.services import read_cache

router = APIRouter(prefix="/v1", tags=["curriculum"])
Session = Annotated[AsyncSession, Depends(get_session)]
TrackKind = Literal["academic", "admission", "job", "madrasah", "technical"]


def _by_ip(request: Request) -> Mapping[str, str]:
    return {"user": f"ip:{client_ip(request)}"}


ReadTier = [Depends(rate_limit("read", _by_ip))]


async def _active_track(session: AsyncSession, track_id: uuid.UUID) -> None:
    track = await repo.get_track(session, track_id)
    if track is None or not track.is_active:
        raise NotFoundError("Track not found")


@router.get("/tracks", response_model=TracksOut, dependencies=ReadTier)
async def list_tracks(
    request: Request, session: Session, kind: TrackKind | None = None
) -> Response:
    rows = await repo.list_tracks(session, kind)
    await session.commit()
    items = [TrackOut.model_validate(r).model_dump(mode="json") for r in rows]
    return cached(request, {"items": items})


@router.get(
    "/tracks/{track_id}/syllabus-versions", response_model=VersionsOut, dependencies=ReadTier
)
async def list_versions(request: Request, session: Session, track_id: uuid.UUID) -> Response:
    await _active_track(session, track_id)
    rows = [v for v in await repo.versions(session, track_id) if v.status == "active"]
    await session.commit()
    return cached(request, {"items": [VersionOut.model_validate(v).model_dump() for v in rows]})


@router.get("/syllabus-versions/{version_id}/tree", response_model=TreeOut, dependencies=ReadTier)
async def tree(
    request: Request,
    session: Session,
    version_id: uuid.UUID,
    root: uuid.UUID | None = None,
    depth: Annotated[int | None, Query(ge=1, le=8)] = None,
) -> Response:
    version = await read_cache.public_version(session, version_id)
    etag = read_cache.tree_etag(version, root, depth)
    version_out = TreeVersionOut.model_validate(version).model_dump(mode="json")
    if request.headers.get("if-none-match"):
        await session.commit()
        probe = cached(request, None, etag)
        if probe.status_code == 304:
            return probe
    picked = read_cache.select_nodes(await read_cache.visible_nodes(session, version), root, depth)
    await session.commit()
    nodes = [NodeOut.model_validate(n).model_dump(mode="json") for n in picked]
    return cached(request, {"version": version_out, "nodes": nodes}, etag)


@router.get("/nodes/{node_id}", response_model=NodeDetailOut, dependencies=ReadTier)
async def node(request: Request, session: Session, node_id: uuid.UUID) -> Response:
    version, detail = await read_cache.node_detail(session, node_id)
    await session.commit()
    body = NodeDetailOut.model_validate(detail).model_dump(mode="json")
    return cached(request, body, read_cache.tree_etag(version, "node", node_id))


@router.get("/tracks/{track_id}/exam-dates", response_model=ExamDatesOut, dependencies=ReadTier)
async def exam_dates(request: Request, session: Session, track_id: uuid.UUID) -> Response:
    await _active_track(session, track_id)
    rows = await repo.exam_dates(session, track_id)
    await session.commit()
    items = [ExamDateOut.model_validate(r).model_dump(mode="json") for r in rows]
    return cached(request, {"items": items})
