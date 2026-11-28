"""Events QB publishes through the outbox (06 §C.7): render requests (step 5) and the
publish, correct and retire events ``qb.set_status`` emits for the CMS workflow (step 6), and
the node-mapping change bulk edit emits (step 7)."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict

from app.modules.nfr import register_payload

VERSION_READY_FOR_RENDER = "question.version_ready_for_render"
NOTE_READY_FOR_RENDER = "concept_note.ready_for_render"
PUBLISHED = "question.published"
CORRECTED = "question.corrected"
RETIRED = "question.retired"
NODES_CHANGED = "question.nodes_changed"


class VersionReadyForRender(BaseModel):
    """``aggregate_id`` is the question version. Emitted at submit and at publish."""

    model_config = ConfigDict(extra="forbid")

    question_id: uuid.UUID


class NoteReadyForRender(BaseModel):
    """``aggregate_id`` is the concept note. Emitted when a note is created or its text changes."""

    model_config = ConfigDict(extra="forbid")

    node_id: uuid.UUID


class QuestionPublished(BaseModel):
    """``aggregate_id`` is the question. Search indexes the version; PRAC and EXAM may pick it
    once it is rendered and indexed."""

    model_config = ConfigDict(extra="forbid")

    question_id: uuid.UUID
    question_version_id: uuid.UUID
    supersedes_id: uuid.UUID | None
    node_ids: list[uuid.UUID]
    tenant_id: uuid.UUID | None


class QuestionCorrected(BaseModel):
    """A published version replaced another. ``key_changed`` drives rescoring (B3)."""

    model_config = ConfigDict(extra="forbid")

    question_id: uuid.UUID
    old_version_id: uuid.UUID
    new_version_id: uuid.UUID
    key_changed: bool


class QuestionRetired(BaseModel):
    """A published version left the bank without a successor (``question.corrected`` covers
    the replaced one)."""

    model_config = ConfigDict(extra="forbid")

    question_id: uuid.UUID
    question_version_id: uuid.UUID


class QuestionNodesChanged(BaseModel):
    """The question's node mapping was edited (question-level, no new version); search
    re-indexes the published version under the new nodes."""

    model_config = ConfigDict(extra="forbid")

    question_id: uuid.UUID
    node_ids: list[uuid.UUID]
    primary_node_id: uuid.UUID


register_payload(VERSION_READY_FOR_RENDER, 1, VersionReadyForRender)
register_payload(NOTE_READY_FOR_RENDER, 1, NoteReadyForRender)
register_payload(PUBLISHED, 1, QuestionPublished)
register_payload(CORRECTED, 1, QuestionCorrected)
register_payload(RETIRED, 1, QuestionRetired)
register_payload(NODES_CHANGED, 1, QuestionNodesChanged)
