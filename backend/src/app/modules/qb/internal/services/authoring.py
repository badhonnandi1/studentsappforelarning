"""Create a question with v1, and new versions (06 §B.4). These run in the caller's transaction:
CMS adds its workflow event, and the import job commits in batches.

- **Create:** ``questions`` + v1 (draft) + content + parts and rubric + node map, in one
  transaction. ``current_version_id`` is a deferred FK, so it can point at v1 straight away.
- **New version:** the question row is locked; ``version_no = max + 1``; ``supersedes_id`` is the
  published version (or null). Without a payload the newest version is copied forward. Only one
  open version (draft, in review or verified) is allowed: a second is 409 ``open_version_exists``.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.ids import uuid7
from app.modules import tax
from app.modules.qb.contracts.authoring import ContentIn, QuestionIn, VersionIn
from app.modules.qb.contracts.question_types import parse_key
from app.modules.qb.contracts.versions import CreatedVersion
from app.modules.qb.internal.models import (
    ConceptNote,
    CqSubpart,
    Question,
    QuestionNodeMap,
    QuestionVersion,
    QvContent,
    RubricPoint,
)
from app.modules.qb.internal.repositories import questions as repo
from app.modules.qb.internal.services import payload, validation


def nfc(value: str | None) -> str | None:
    return None if value is None else unicodedata.normalize("NFC", value)


def content_sha256(content: ContentIn) -> bytes:
    canonical = json.dumps(content.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).digest()


async def _check_refs(session: AsyncSession, body: VersionIn) -> None:
    if body.source.board is not None and not await tax.board_exists(session, body.source.board):
        raise ValidationAppError("Unknown board", details={"field": "version.source.board"})
    if body.concept_note_id is not None and await session.get(
        ConceptNote, body.concept_note_id
    ) is None:  # fmt: skip
        raise ValidationAppError(
            "Unknown concept note", details={"field": "version.concept_note_id"}
        )


async def _check_nodes(
    session: AsyncSession, node_ids: list[uuid.UUID], primary: uuid.UUID
) -> None:
    if primary not in node_ids:
        raise ValidationAppError(
            "The primary node must be one of node_ids", details={"field": "primary_node_id"}
        )
    found = {node.id for node in await tax.get_nodes(session, node_ids)}
    missing = [str(i) for i in node_ids if i not in found]
    if missing:
        raise NotFoundError("Taxonomy node not found", details={"node_ids": missing})


def _normalised(content: ContentIn) -> ContentIn:
    options = [o.model_copy(update={"text": nfc(o.text)}) for o in content.options or []]
    return content.model_copy(update={
        "body": nfc(content.body), "stimulus": nfc(content.stimulus),
        "explanation": nfc(content.explanation), "options": options or None,
    })  # fmt: skip


async def _write(
    session: AsyncSession,
    question: Question,
    body: VersionIn,
    *,
    version_no: int,
    author_id: uuid.UUID,
    supersedes_id: uuid.UUID | None,
) -> QuestionVersion:
    version = QuestionVersion(
        id=uuid7(), question_id=question.id, tenant_id=question.tenant_id, version_no=version_no,
        answer_key=parse_key(question.type, body.answer_key).model_dump(mode="json"), marks=body.marks, time_estimate_s=body.time_estimate_s,
        difficulty_author=body.difficulty_author, bloom_level=body.bloom_level,
        source=body.source.model_dump(mode="json", exclude_none=True),
        source_board=body.source.board, source_year=body.source.year,
        source_kind=body.source.kind, tags=body.tags, video_url=body.video_url,
        concept_note_id=body.concept_note_id, status="draft", supersedes_id=supersedes_id,
        authored_by=author_id,
    )  # fmt: skip
    session.add(version)
    await session.flush()  # rows in FK order: the questions <-> versions cycle defeats sorting
    for lang, raw in body.content.items():
        content = _normalised(raw)
        dumped = content.model_dump(mode="json", exclude_none=True)
        session.add(QvContent(
            question_version_id=version.id, lang=lang, tenant_id=question.tenant_id,
            body=content.body, options=dumped.get("options"), stimulus=content.stimulus,
            explanation=content.explanation, content_sha256=content_sha256(content),
        ))  # fmt: skip
    for part in body.subparts:
        row = CqSubpart(id=uuid7(), question_version_id=version.id,
                        **part.model_dump(exclude={"rubric"}))  # fmt: skip
        session.add(row)
        await session.flush()
        session.add_all(
            RubricPoint(id=uuid7(), subpart_id=row.id, authored_by=author_id, **p.model_dump())
            for p in part.rubric
        )
    return version


async def create_question(
    session: AsyncSession,
    author_id: uuid.UUID,
    body: QuestionIn,
    *,
    tenant_id: uuid.UUID | None = None,
) -> CreatedVersion:
    validation.check(body.type, body.version).raise_if_errors()
    await _check_nodes(session, body.node_ids, body.primary_node_id)
    await _check_refs(session, body.version)
    question = Question(
        id=uuid7(), type=body.type, tenant_id=tenant_id, status="draft",
        source_rights=body.source_rights, rights_note=body.rights_note, created_by=author_id,
    )  # fmt: skip
    session.add(question)
    await session.flush()
    version = await _write(session, question, body.version, version_no=1, author_id=author_id,
                     supersedes_id=None)  # fmt: skip
    question.current_version_id = version.id
    session.add_all(
        QuestionNodeMap(
            question_id=question.id, node_id=node_id, is_primary=node_id == body.primary_node_id
        )
        for node_id in dict.fromkeys(body.node_ids)
    )
    await session.flush()
    return CreatedVersion(question_id=question.id, question_version_id=version.id,
                          version_no=1, status="draft")  # fmt: skip


async def new_version(
    session: AsyncSession,
    question_id: uuid.UUID,
    author_id: uuid.UUID,
    body: VersionIn | None,
) -> CreatedVersion:
    question = await repo.lock(session, question_id)
    if question is None:
        raise NotFoundError("Question not found")
    if await repo.version_in(session, question_id, repo.OPEN) is not None:
        raise ConflictError("This question already has an open version",
                            code="open_version_exists")  # fmt: skip
    if body is None:
        latest = await repo.version_in(session, question_id, ("published", "retired"))
        if latest is None:  # pragma: no cover - a question always has a version
            raise NotFoundError("Question has no version")
        body = await payload.of_version(session, latest)
    validation.check(question.type, body).raise_if_errors()
    await _check_refs(session, body)
    published = await repo.version_in(session, question_id, ("published",))
    version = await _write(
        session, question, body, version_no=await repo.next_version_no(session, question_id),
        author_id=author_id, supersedes_id=None if published is None else published.id,
    )  # fmt: skip
    await session.flush()
    return CreatedVersion(question_id=question.id, question_version_id=version.id,
                          version_no=version.version_no, status="draft")  # fmt: skip
