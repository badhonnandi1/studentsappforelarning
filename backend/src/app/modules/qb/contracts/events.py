"""Events QB publishes through the outbox (06 §C.7). Step 5 adds the render requests; the
publish, correct and retire events arrive with the CMS workflow (step 6)."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict

from app.modules.nfr import register_payload

VERSION_READY_FOR_RENDER = "question.version_ready_for_render"
NOTE_READY_FOR_RENDER = "concept_note.ready_for_render"


class VersionReadyForRender(BaseModel):
    """``aggregate_id`` is the question version. Emitted at submit and at publish."""

    model_config = ConfigDict(extra="forbid")

    question_id: uuid.UUID


class NoteReadyForRender(BaseModel):
    """``aggregate_id`` is the concept note. Emitted when a note is created or its text changes."""

    model_config = ConfigDict(extra="forbid")

    node_id: uuid.UUID


register_payload(VERSION_READY_FOR_RENDER, 1, VersionReadyForRender)
register_payload(NOTE_READY_FOR_RENDER, 1, NoteReadyForRender)
