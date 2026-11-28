"""PRAC (practice): practice sessions and answers. Public API of the module.

Other modules import only from here. Build 3 step 2 adds sessions: start (eight kinds, one
``NextQuestionPolicy``), read and abandon.
"""

from __future__ import annotations

from typing import Any

CODE = "PRAC"
SCHEMA = "practice"


def routers() -> list[Any]:
    from app.modules.prac.internal.routes import sessions

    return [sessions.router]


__all__ = ["CODE", "SCHEMA", "routers"]
