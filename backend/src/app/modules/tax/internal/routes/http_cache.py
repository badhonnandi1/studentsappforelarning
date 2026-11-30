"""ETag and ``Cache-Control`` for the public curriculum reads (06 §C.6): edge-cached 5 min."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import Request, Response
from fastapi.responses import JSONResponse

MAX_AGE_S = 300
CACHE_CONTROL = f"public, max-age={MAX_AGE_S}"


def body_etag(body: Any) -> str:
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
    return '"b' + hashlib.sha256(raw.encode()).hexdigest()[:24] + '"'


def not_modified(request: Request, etag: str) -> bool:
    header = request.headers.get("if-none-match")
    if header is None:
        return False
    tags = {tag.strip().removeprefix("W/") for tag in header.split(",")}
    return "*" in tags or etag in tags


def headers(etag: str) -> dict[str, str]:
    return {"ETag": etag, "Cache-Control": CACHE_CONTROL}


def cached(request: Request, body: Any, etag: str | None = None) -> Response:
    """200 with the body, or 304 when the client already holds this ETag."""
    tag = etag or body_etag(body)
    if not_modified(request, tag):
        return Response(status_code=304, headers=headers(tag))
    return JSONResponse(body, headers=headers(tag))
