"""Preview a payload or a stored version in one language (06 §D.2 ``:preview``).

The same renderer and sanitiser as the ``qb.render`` job, called synchronously with the
``KATEX_TIMEOUT_MS`` budget (3 s); a renderer outage is 503 ``unavailable``. TeX errors are not
fatal: they come back as warnings next to KaTeX's red fallback, so editors can fix them.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, UnavailableError, ValidationAppError
from app.modules.qb.contracts.authoring import VersionIn
from app.modules.qb.internal.render import katex_cli
from app.modules.qb.internal.render.content import Rendered, Source, render_sources
from app.modules.qb.internal.repositories import questions as repo
from app.modules.qb.internal.services.payload import of_version
from app.modules.qb.internal.services.text import nfc, prompts


def _source(body: VersionIn, lang: str) -> Source:
    content = body.content.get(lang)  # type: ignore[call-overload]
    if content is None:
        raise ValidationAppError("The payload has no content in this language",
                                 details={"fields": [{"loc": ["body", "lang"], "msg": lang}]})  # fmt: skip
    labels = [p.label for p in body.subparts]
    return Source(
        lang=lang, body=nfc(content.body) or "", stimulus=nfc(content.stimulus),
        options=[o.model_dump(exclude_none=True) for o in content.options or []],
        explanation=nfc(content.explanation),
        parts=list(zip(labels, [nfc(p) or "" for p in prompts(lang, body.subparts)], strict=True)),
    )  # fmt: skip


def preview_out(out: Rendered) -> dict[str, Any]:
    return {
        "html": {"body": out.html, "options": out.options, "explanation": out.explanation},
        "warnings": [{"field": name, "message": err} for name, err in out.failures],
    }


async def preview(
    session: AsyncSession,
    lang: str,
    *,
    payload: VersionIn | None = None,
    version_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Exactly one of ``payload`` and ``version_id``. Reads only: no transaction needed."""
    if (payload is None) == (version_id is None):
        raise ValueError("give a payload or a version id")
    if payload is None:
        version = await repo.get_version(session, version_id)  # type: ignore[arg-type]
        if version is None:
            raise NotFoundError("Question version not found")
        payload = await of_version(session, version)
    try:
        (out,) = await render_sources([_source(payload, lang)])
    except katex_cli.KatexUnavailable as exc:
        raise UnavailableError("The preview renderer is unavailable") from exc
    return preview_out(out)
