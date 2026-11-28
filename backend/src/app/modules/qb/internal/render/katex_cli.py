"""Run ``tools/katex-render`` once per batch: JSON lines in on stdin, JSON lines out (06 §C.5).

One process renders every TeX span of a version (or a preview), so Node starts once per job.
A TeX error is data (``TexResult.error``, with KaTeX's red fallback HTML so editors still see the
source); a missing Node, a crash or a timeout is :class:`KatexUnavailable`, which the render job
lets propagate (the worker retries) and the preview turns into 503 ``unavailable``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from app.core.settings import get_settings

BACKEND_DIR = Path(__file__).resolve().parents[6]
MAX_ERROR = 500


class KatexUnavailable(Exception):  # noqa: N818 - reads as a state, like TimeoutError
    """The renderer could not run: Node missing, crashed or timed out."""


@dataclass(frozen=True)
class TexItem:
    id: str
    tex: str
    display: bool


@dataclass(frozen=True)
class TexResult:
    html: str
    error: str | None = None


def cli_path() -> Path:
    path = Path(get_settings().katex_cli_path)
    return path if path.is_absolute() else BACKEND_DIR / path


def _parse(out: bytes, items: Sequence[TexItem]) -> dict[str, TexResult]:
    results: dict[str, TexResult] = {}
    for line in out.decode().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        error = row.get("error")
        results[str(row["id"])] = TexResult(
            html=str(row.get("html", "")), error=None if error is None else str(error)[:MAX_ERROR]
        )
    missing = [i.id for i in items if i.id not in results]
    if missing:
        raise KatexUnavailable(f"katex-render returned no result for {len(missing)} item(s)")
    return results


async def render(
    items: Sequence[TexItem], *, timeout_ms: int | None = None
) -> dict[str, TexResult]:
    """Render every item; results by ``TexItem.id``. An empty batch starts no process."""
    if not items:
        return {}
    settings = get_settings()
    timeout = (timeout_ms or settings.katex_timeout_ms) / 1000
    stdin = "".join(
        json.dumps({"id": i.id, "tex": i.tex, "display": i.display}, ensure_ascii=False) + "\n"
        for i in items
    ).encode()
    try:
        proc = await asyncio.create_subprocess_exec(
            settings.katex_node_bin, str(cli_path()),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )  # fmt: skip
    except OSError as exc:
        raise KatexUnavailable(f"cannot start katex-render: {exc.__class__.__name__}") from exc
    try:
        out, err = await asyncio.wait_for(proc.communicate(stdin), timeout)
    except TimeoutError as exc:
        proc.kill()
        await proc.wait()
        raise KatexUnavailable(f"katex-render timed out after {timeout:.1f}s") from exc
    if proc.returncode != 0:
        raise KatexUnavailable(f"katex-render exited {proc.returncode}: {err.decode()[:MAX_ERROR]}")
    try:
        return _parse(out, items)
    except (ValueError, KeyError) as exc:
        raise KatexUnavailable("katex-render wrote output that is not JSON lines") from exc
