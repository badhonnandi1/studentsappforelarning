"""``qbank.question_node_map`` (TAX-03): mapping is per question, so a correction keeps it."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Index, false
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, created_at


class QuestionNodeMap(Base):
    __tablename__ = "question_node_map"
    __table_args__ = (
        Index("ix_question_node_map_node_id_question_id", "node_id", "question_id"),
        {"schema": "qbank"},
    )

    question_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("qbank.questions.id"), primary_key=True
    )
    node_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("curriculum.taxonomy_nodes.id"), primary_key=True
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    created_at: Mapped[datetime] = created_at()
