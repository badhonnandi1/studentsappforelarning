"""TAX (curriculum): tracks, syllabus versions and the taxonomy tree. Public API of the module.

Other modules read the curriculum only through these functions and ``contracts.dto``; every
call runs in the caller's session and transaction.
"""

from __future__ import annotations

from typing import Any

from app.modules.tax.contracts.dto import (
    ExamDateDTO,
    LevelDTO,
    NodeDTO,
    SyllabusVersionDTO,
    TrackDTO,
    TreeDTO,
)
from app.modules.tax.internal.services.lookup import (
    board_exists,
    get_ancestors,
    get_exam_date,
    get_levels,
    get_node,
    get_nodes,
    get_subtree_ids,
    get_syllabus_version,
    get_top_level_keys,
    get_track,
    get_track_roots,
    get_tree,
    get_version_for_year,
    is_descendant,
)
from app.modules.tax.internal.services.tree_import import ImportResult as TreeImportResult
from app.modules.tax.internal.services.tree_import import import_tree_in
from app.modules.tax.internal.services.tree_import import parse as parse_tree_rows

CODE = "TAX"
SCHEMA = "curriculum"

__all__ = [
    "CODE",
    "SCHEMA",
    "ExamDateDTO",
    "LevelDTO",
    "NodeDTO",
    "SyllabusVersionDTO",
    "TrackDTO",
    "TreeDTO",
    "TreeImportResult",
    "board_exists",
    "get_ancestors",
    "get_exam_date",
    "get_levels",
    "get_node",
    "get_nodes",
    "get_subtree_ids",
    "get_syllabus_version",
    "get_top_level_keys",
    "get_track",
    "get_track_roots",
    "get_tree",
    "get_version_for_year",
    "import_tree_in",
    "is_descendant",
    "parse_tree_rows",
    "routers",
]


def routers() -> list[Any]:
    from app.modules.tax.internal.routes import admin, public

    return [public.router, admin.router]
