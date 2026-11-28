"""A stored version as an authoring payload: copy-forward, CMS drafts and the admin view."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.qb.contracts.authoring import VersionIn
from app.modules.qb.internal.models import QuestionVersion
from app.modules.qb.internal.repositories import questions as repo

PART_FIELDS = ("label", "ordinal", "marks", "bloom_level", "prompt_bn", "prompt_en",
               "model_answer_bn", "model_answer_en")  # fmt: skip
RUBRIC_FIELDS = ("ordinal", "description_bn", "description_en", "marks")


def _pick(row: object, fields: tuple[str, ...]) -> dict[str, Any]:
    return {f: getattr(row, f) for f in fields if getattr(row, f) is not None}


async def of_version(session: AsyncSession, version: QuestionVersion) -> VersionIn:
    content = {
        row.lang: {
            k: v
            for k, v in {
                "body": row.body,
                "options": row.options,
                "stimulus": row.stimulus,
                "explanation": row.explanation,
            }.items()
            if v is not None
        }
        for row in await repo.content_of(session, version.id)
    }
    subparts = [
        {**_pick(part, PART_FIELDS), "rubric": [_pick(p, RUBRIC_FIELDS) for p in points]}
        for part, points in await repo.subparts_of(session, version.id)
    ]
    return VersionIn.model_validate({
        "answer_key": version.answer_key, "marks": version.marks,
        "time_estimate_s": version.time_estimate_s,
        "difficulty_author": version.difficulty_author, "bloom_level": version.bloom_level,
        "source": version.source, "tags": version.tags, "video_url": version.video_url,
        "concept_note_id": version.concept_note_id, "content": content, "subparts": subparts,
    })  # fmt: skip
