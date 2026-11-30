"""Render one language of a version: stimulus, body and part prompts, options, explanation.

``rendered_html`` holds the whole question face in fixed wrappers (classes ``qb-stimulus``,
``qb-body``, ``qb-parts``); ``rendered_options`` is ``[{label, html, column?}]``; and
``rendered_explanation`` is HTML. All TeX across every source goes to KaTeX in one batch.
"""

from __future__ import annotations

import html
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from app.modules.qb.internal.render import katex_cli
from app.modules.qb.internal.render.tex import Field, join, split


@dataclass(frozen=True)
class Source:
    lang: str
    body: str
    stimulus: str | None = None
    options: Sequence[dict[str, Any]] = ()
    explanation: str | None = None
    parts: Sequence[tuple[str, str]] = ()  # (label, prompt)


@dataclass
class Rendered:
    lang: str
    html: str
    options: list[dict[str, Any]] | None
    explanation: str | None
    failures: list[tuple[str, str]] = field(default_factory=list)  # (field, error)


def _fields(i: int, src: Source) -> dict[str, Field]:
    fields = {"body": split(f"{i}:b", "body", src.body)}
    if src.stimulus:
        fields["stimulus"] = split(f"{i}:s", "stimulus", src.stimulus)
    if src.explanation:
        fields["explanation"] = split(f"{i}:e", "explanation", src.explanation)
    for n, option in enumerate(src.options):
        fields[f"option:{n}"] = split(f"{i}:o{n}", "options", str(option["text"]))
    for n, (_, prompt) in enumerate(src.parts):
        fields[f"part:{n}"] = split(f"{i}:p{n}", "subpart", prompt)
    return fields


def _assemble(src: Source, joined: dict[str, Any]) -> Rendered:
    failures = [(joined[k][0], joined[k][1].error) for k in joined if joined[k][1].error]
    face = []
    if "stimulus" in joined:
        face.append(f'<div class="qb-stimulus">{joined["stimulus"][1].html}</div>')
    face.append(f'<div class="qb-body">{joined["body"][1].html}</div>')
    if src.parts:
        items = "".join(
            f'<li><span class="qb-part-label">{html.escape(label)}</span> '
            f"{joined[f'part:{n}'][1].html}</li>"
            for n, (label, _) in enumerate(src.parts)
        )
        face.append(f'<ol class="qb-parts">{items}</ol>')
    options = None
    if src.options:
        options = [
            {"label": o["label"], "html": joined[f"option:{n}"][1].html}
            | ({"column": o["column"]} if o.get("column") else {})
            for n, o in enumerate(src.options)
        ]
    explanation = joined["explanation"][1].html if "explanation" in joined else None
    unique = list(dict.fromkeys(failures))  # one row per field and message
    return Rendered(src.lang, "".join(face), options, explanation, unique)


async def render_sources(
    sources: Sequence[Source], *, timeout_ms: int | None = None
) -> list[Rendered]:
    """Raises :class:`katex_cli.KatexUnavailable` when the renderer cannot run."""
    per_source = [_fields(i, src) for i, src in enumerate(sources)]
    items = [item for fields in per_source for f in fields.values() for item in f.items]
    results = await katex_cli.render(items, timeout_ms=timeout_ms)
    return [
        _assemble(src, {key: (f.name, join(f, results)) for key, f in fields.items()})
        for src, fields in zip(sources, per_source, strict=True)
    ]
