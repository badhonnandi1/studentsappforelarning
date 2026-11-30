"""Lite mode (OFF-01): ``X-Lite-Mode: 1`` or ``?lite=1`` asks for text-first payloads.

With lite mode on, question media come as ``media_ref`` handles rather than signed URLs, so a
slow connection loads the text and fetches images only on demand.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Header, Query

TRUE = frozenset({"1", "true", "yes", "on"})


def lite_mode(
    x_lite_mode: Annotated[str | None, Header()] = None,
    lite: Annotated[str | None, Query()] = None,
) -> bool:
    return any((v or "").strip().lower() in TRUE for v in (x_lite_mode, lite))
