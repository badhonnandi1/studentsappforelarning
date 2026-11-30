"""QB (qbank): question bank. Public API of the module.

Other modules read questions only through these functions and the ``contracts`` DTOs; every
call runs in the caller's session and transaction.

- **Answer keys:** ``parse_key``/``parse_response`` validate key and response JSON per type,
  ``keys_equal`` backs blind verification, ``score_response`` auto-scores one response.
- **Authoring:** ``create_question`` (v1, draft) and ``new_version`` (CMS and imports).
- **Reads:** ``get_versions`` (frozen DTOs, no key unless asked, cached once selectable) and
  ``get_selectable_versions`` (candidates for PRAC and EXAM).
- **Workflow (CMS):** ``version_state`` (optionally locked), ``set_status`` (applies a checked
  transition and emits its events), ``check_submittable``, ``question_summary`` and
  ``open_version_ids``.
- **Rendering:** ``request_render`` (CMS, at submit and publish) feeds the ``qb.render``
  consumer, registered when this package is imported; ``preview`` renders synchronously.
- **Search:** the ``search.index`` consumer (registered on import) keeps ``search_documents``
  in step; ``reindex_question`` runs it inline.
- **Admin list and bulk (CMS):** ``list_questions``, ``question_rows``, ``set_node_map`` and
  ``edit_metadata``.
- **Learner reads (PRAC):** ``get_paper`` (with items), ``list_papers`` (published, no
  items), ``get_concept_note``, ``concept_note_for`` (a topic's concept card) and
  ``get_primary_nodes``.
- **Media:** ``prepare_media`` (check an upload, copy it to the content bucket),
  ``attach_media``, ``media_of`` and ``media_url`` (a 10-minute signed GET). Publishing checks
  the ``media:{id}`` references and the Bangla alt text.
"""

from __future__ import annotations

from typing import Any

from app.modules.qb.contracts.authoring import QuestionIn, VersionIn
from app.modules.qb.contracts.imports import (
    COMMIT_BATCH,
    QUESTION_KINDS,
    ImportDefaults,
    ImportJobView,
    ImportRowView,
    ParsedRow,
)
from app.modules.qb.contracts.learner import ConceptNoteDTO, PaperDTO, PaperItemDTO, PaperListing
from app.modules.qb.contracts.listing import ListFilter, QuestionRow
from app.modules.qb.contracts.media import MediaView, PreparedMedia
from app.modules.qb.contracts.question_types import (
    AUTO_SCORED,
    OPTION_TYPES,
    QUESTION_TYPES,
    WRITTEN_TYPES,
    AnswerKey,
    QuestionType,
    Response,
    parse_key,
    parse_response,
)
from app.modules.qb.contracts.scoring import Score
from app.modules.qb.contracts.selection import Candidate, SelectableFilter
from app.modules.qb.contracts.versions import CreatedVersion, QuestionVersionDTO
from app.modules.qb.contracts.workflow import QuestionSummary, VersionState, VersionSummary
from app.modules.qb.internal.render import render_job  # noqa: F401 - registers the consumer
from app.modules.qb.internal.services import search_index  # noqa: F401 - registers the consumer
from app.modules.qb.internal.services.authoring import create_question, new_version
from app.modules.qb.internal.services.bulk_edit import edit_metadata, set_node_map
from app.modules.qb.internal.services.imports import (
    add_import_rows,
    check_question,
    create_import,
    import_counts,
    import_job,
    import_report,
    import_rows,
    mark_import_row,
    parse_import,
    update_import,
)
from app.modules.qb.internal.services.key_compare import keys_equal
from app.modules.qb.internal.services.learner_read import (
    concept_note_for,
    get_concept_note,
    get_paper,
    get_primary_nodes,
    list_papers,
)
from app.modules.qb.internal.services.listing import current_rows, list_questions, question_rows
from app.modules.qb.internal.services.media import (
    attach_media,
    media_of,
    media_url,
    prepare_media,
)
from app.modules.qb.internal.services.preview import preview
from app.modules.qb.internal.services.read import (
    forget_versions,
    get_selectable_versions,
    get_versions,
)
from app.modules.qb.internal.services.render_requests import request_render
from app.modules.qb.internal.services.scoring import score_response
from app.modules.qb.internal.services.search_index import reindex_question
from app.modules.qb.internal.services.status import set_status, version_state
from app.modules.qb.internal.services.workflow_read import (
    check_submittable,
    open_version_ids,
    question_summary,
)

CODE = "QB"
SCHEMA = "qbank"

__all__ = [
    "AUTO_SCORED",
    "CODE",
    "COMMIT_BATCH",
    "OPTION_TYPES",
    "QUESTION_KINDS",
    "QUESTION_TYPES",
    "SCHEMA",
    "WRITTEN_TYPES",
    "AnswerKey",
    "Candidate",
    "ConceptNoteDTO",
    "CreatedVersion",
    "ImportDefaults",
    "ImportJobView",
    "ImportRowView",
    "ListFilter",
    "MediaView",
    "PaperDTO",
    "PaperItemDTO",
    "PaperListing",
    "ParsedRow",
    "PreparedMedia",
    "QuestionIn",
    "QuestionRow",
    "QuestionSummary",
    "QuestionType",
    "QuestionVersionDTO",
    "Response",
    "Score",
    "SelectableFilter",
    "VersionIn",
    "VersionState",
    "VersionSummary",
    "add_import_rows",
    "attach_media",
    "check_question",
    "check_submittable",
    "concept_note_for",
    "create_import",
    "create_question",
    "current_rows",
    "edit_metadata",
    "forget_versions",
    "get_concept_note",
    "get_paper",
    "get_primary_nodes",
    "get_selectable_versions",
    "get_versions",
    "import_counts",
    "import_job",
    "import_report",
    "import_rows",
    "keys_equal",
    "list_papers",
    "list_questions",
    "mark_import_row",
    "media_of",
    "media_url",
    "new_version",
    "open_version_ids",
    "parse_import",
    "parse_key",
    "parse_response",
    "prepare_media",
    "preview",
    "question_rows",
    "question_summary",
    "reindex_question",
    "request_render",
    "routers",
    "score_response",
    "set_node_map",
    "set_status",
    "update_import",
    "version_state",
]


def routers() -> list[Any]:
    from app.modules.qb.internal.routes import admin_papers

    return [admin_papers.router]
