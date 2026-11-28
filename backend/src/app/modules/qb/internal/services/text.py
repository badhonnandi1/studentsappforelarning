"""Text helpers shared by authoring, rendering and preview: NFC and the content hash.

``content_sha256`` covers what the render job draws for one language (the content fields and
the part prompts), so two versions with equal hashes can share one finished render.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections.abc import Sequence
from typing import Protocol

from app.modules.qb.contracts.authoring import ContentIn, SubpartIn

RUBRIC_TEXT = ("description_bn", "description_en")


def nfc(value: str | None) -> str | None:
    return None if value is None else unicodedata.normalize("NFC", value)


class Prompted(Protocol):
    @property
    def prompt_bn(self) -> str: ...
    @property
    def prompt_en(self) -> str | None: ...


def prompts(lang: str, parts: Sequence[Prompted]) -> list[str]:
    """A language's part prompts, rendered into its body (English falls back to Bangla)."""
    return [p.prompt_bn if lang == "bn" else (p.prompt_en or p.prompt_bn) for p in parts]


def content_sha256(content: ContentIn, part_prompts: Sequence[str] = ()) -> bytes:
    """What the render job draws for one language; equal hashes reuse a finished render."""
    data = {**content.model_dump(mode="json"), "subparts": list(part_prompts)}
    canonical = json.dumps(data, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).digest()


def nfc_part(model: SubpartIn) -> SubpartIn:
    text = {k: nfc(v) for k, v in model.model_dump().items() if k.startswith(("prompt", "model"))}
    rubric = [
        r.model_copy(update={k: nfc(getattr(r, k)) for k in RUBRIC_TEXT}) for r in model.rubric
    ]
    return model.model_copy(update={**text, "rubric": rubric})


def nfc_content(content: ContentIn) -> ContentIn:
    options = [o.model_copy(update={"text": nfc(o.text)}) for o in content.options or []]
    return content.model_copy(update={
        "body": nfc(content.body), "stimulus": nfc(content.stimulus),
        "explanation": nfc(content.explanation), "options": options or None,
    })  # fmt: skip
