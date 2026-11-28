"""``QuestionPayload`` per session item (07 §C.3; 14 §2). A payload never carries a key: the
key and explanation come back with the answer result, in Learn and Test mode alike.

Lite mode (OFF-01) sends ``media_ref`` (``media:{id}``) instead of a signed URL, so the client
fetches media only when it wants them. A lite payload over 30 KB compressed per 10 items is
logged: the OFF-02 gate is a test, and this shows drift in production.
"""

from __future__ import annotations

import json
import uuid
import zlib
from collections.abc import Sequence
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import qb

log = structlog.get_logger(__name__)
LITE_BUDGET_PER_10 = 30_000


def _content(version: qb.QuestionVersionDTO, lang: str) -> Any:
    for c in version.content:
        if c.lang == lang:
            return c
    return version.content[0] if version.content else None


async def _media(
    session: AsyncSession, version: qb.QuestionVersionDTO, lang: str, lite: bool
) -> list[dict[str, Any]]:
    out = []
    for m in await qb.media_of(session, version.question_id):
        if m.question_version_id != version.id:
            continue
        alt = (m.alt_text_en if lang == "en" else None) or m.alt_text_bn
        ref: dict[str, Any] = (
            {"media_ref": f"media:{m.id}"} if lite else {"url": await qb.media_url(m.storage_key)}
        )
        out.append({"kind": m.kind, "alt": alt, **ref})
    return out


def _prompt(part: Any, lang: str) -> str:
    return str((part.prompt_en if lang == "en" else None) or part.prompt_bn)


async def build(
    session: AsyncSession,
    items: Sequence[tuple[int, uuid.UUID]],  # (position, question_version_id)
    *,
    lang: str,
    lite: bool,
) -> list[dict[str, Any]]:
    versions = {v.id: v for v in await qb.get_versions(session, [v for _, v in items])}
    out = []
    for position, version_id in items:
        version = versions.get(version_id)
        if version is None:  # pinned versions are never deleted (FK RESTRICT)
            continue
        content = _content(version, lang)
        options = (content.rendered_options or ()) if content else ()
        out.append({
            "position": position, "question_version_id": version.id,
            "question_id": version.question_id, "type": version.type,
            "lang": content.lang if content else lang,
            "body_html": (content.rendered_html or "") if content else "",
            "options": [{"label": o["label"], "html": o["html"]} for o in options],
            "media": await _media(session, version, lang, lite),
            "marks": version.marks, "time_estimate_s": version.time_estimate_s,
            "subparts": [{"id": p.id, "label": p.label, "ordinal": p.ordinal, "marks": p.marks,
                          "prompt": _prompt(p, lang)} for p in version.subparts],
        })  # fmt: skip
    if lite and out:
        size = len(zlib.compress(json.dumps(out, default=str).encode()))
        if size > LITE_BUDGET_PER_10 * max(1, len(out)) / 10:
            log.warning("lite_payload_over_budget", bytes=size, items=len(out))
    return out
