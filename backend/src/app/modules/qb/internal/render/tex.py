"""Split authored text into markup and TeX spans, and join it back after KaTeX (06 §C.5).

Authoring syntax (recorded in BUILD_02_DECISIONS_2.md, step 5):

- ``$...$`` is inline math (no line break inside); ``$$...$$`` is display math (may span lines);
  ``\\$`` is a literal dollar sign. An unmatched ``$`` stays as text.
- ``![alt](media:{uuid})`` is an image from ``question_media``; it becomes
  ``<img src="media:{uuid}" alt="...">`` and the read path signs it.
- Everything else is markup the sanitiser filters (simple tags such as tables are kept). Line
  breaks are kept as text; clients render with ``white-space: pre-line``.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass

from app.modules.qb.internal.render.html_sanitize import clean
from app.modules.qb.internal.render.katex_cli import TexItem, TexResult

TOKEN = re.compile(
    r"(?P<dollar>\\\$)"
    r"|\$\$(?P<display>[\s\S]+?)\$\$"
    r"|\$(?P<inline>[^$\n]+?)\$"
    r"|!\[(?P<alt>[^\]\n]{0,300})\]\((?P<media>media:[0-9a-f-]{36})\)"
)


@dataclass(frozen=True)
class Field:
    """One piece of text to render: chunks are markup strings or TeX items."""

    name: str
    chunks: tuple[str | TexItem, ...]

    @property
    def items(self) -> list[TexItem]:
        return [c for c in self.chunks if isinstance(c, TexItem)]


def split(prefix: str, name: str, text: str) -> Field:
    """``prefix`` makes item ids unique across the fields of one batch."""
    chunks: list[str | TexItem] = []
    pos = 0
    for n, match in enumerate(TOKEN.finditer(text)):
        chunks.append(text[pos : match.start()])
        pos = match.end()
        if match["dollar"]:
            chunks.append("$")
        elif match["media"]:
            alt = html.escape(match["alt"], quote=True)
            chunks.append(f'<img src="{match["media"]}" alt="{alt}">')
        else:
            display = match["display"] is not None
            tex = match["display"] if display else match["inline"]
            chunks.append(TexItem(id=f"{prefix}:{n}", tex=tex.strip(), display=display))
    chunks.append(text[pos:])
    return Field(name=name, chunks=tuple(c for c in chunks if c != ""))


@dataclass(frozen=True)
class Joined:
    html: str
    error: str | None


def join(field: Field, results: dict[str, TexResult]) -> Joined:
    """Sanitised HTML for the field, with the first TeX error (if any)."""
    parts: list[str] = []
    error: str | None = None
    for chunk in field.chunks:
        if isinstance(chunk, str):
            parts.append(chunk)
            continue
        result = results[chunk.id]
        parts.append(result.html)
        error = error or result.error
    return Joined(html=clean("".join(parts)), error=error)
