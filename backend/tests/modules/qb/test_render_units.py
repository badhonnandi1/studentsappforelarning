"""Unit tests: the TeX splitter, the HTML sanitiser and the KaTeX CLI's failure modes."""

from __future__ import annotations

import sys

import pytest

from app.core.settings import get_settings
from app.modules.qb.internal.render import katex_cli
from app.modules.qb.internal.render.html_sanitize import clean
from app.modules.qb.internal.render.katex_cli import KatexUnavailable, TexItem
from app.modules.qb.internal.render.tex import split

MEDIA = "media:0192f0aa-1111-7222-8333-444455556666"


def test_split_inline_display_escaped_dollar_and_media() -> None:
    field = split("0:b", "body", f'দাম \\$5, $a$ ও $$\n\\sum x\n$$ ![ছবি "১"]({MEDIA}) $ একা')
    assert [(i.tex, i.display) for i in field.items] == [("a", False), ("\\sum x", True)]
    text = "".join(c for c in field.chunks if isinstance(c, str))
    assert "দাম $5" in text
    assert f'<img src="{MEDIA}" alt="ছবি &quot;১&quot;">' in text
    assert text.endswith("$ একা")  # an unmatched dollar stays as text
    assert len({i.id for i in field.items}) == 2


@pytest.mark.parametrize(
    ("dirty", "kept"),
    [
        ("<script>alert(1)</script>x", "x"),
        ('<img src="x" onerror="alert(1)">', "<img>"),
        ('<img src="//evil.example/a.png">', "<img>"),
        ('<img src="data:image/png;base64,AA==">', "<img>"),
        (f'<img src="{MEDIA}" alt="a">', f'<img src="{MEDIA}" alt="a">'),
        ('<a href="javascript:alert(1)">l</a>', "l"),
        ('<span style="background:url(https://e.example)">s</span>', '<span style="">s</span>'),
        ('<td colspan="2" onclick="x">1</td>', "1"),
        ("<table><tr><td colspan=2>1</td></tr></table>",
         '<table><tbody><tr><td colspan="2">1</td></tr></tbody></table>'),
        ("<!-- c --><style>p{}</style><iframe src=x></iframe>t", "t"),
        ('<svg><script>1</script><path d="M0 0" onload="x"/></svg>', '<svg><path d="M0 0"></path></svg>'),
    ],
)  # fmt: skip
def test_sanitiser_allow_list(dirty: str, kept: str) -> None:
    assert clean(dirty) == kept


ITEM = [TexItem(id="1", tex="x", display=False)]


async def test_empty_batch_starts_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "katex_node_bin", "/nonexistent/node")
    assert await katex_cli.render([]) == {}


async def test_missing_node_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "katex_node_bin", "/nonexistent/node")
    with pytest.raises(KatexUnavailable, match="cannot start"):
        await katex_cli.render(ITEM)


@pytest.mark.parametrize(
    ("script", "match"),
    [
        ("import time; time.sleep(5)", "timed out"),
        ("import sys; sys.exit(3)", "exited 3"),
        ("print('not json')", "not JSON lines"),
        ('print(\'{"id": "other", "html": ""}\')', "no result"),
    ],
)
async def test_cli_failures_are_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object, script: str, match: str
) -> None:
    """Stand a Python script in for Node to drive each failure path."""
    path = f"{tmp_path}/fake.py"
    with open(path, "w") as fh:  # noqa: ASYNC230 - test setup
        fh.write(f"import sys; sys.stdin.read()\n{script}\n")
    monkeypatch.setattr(get_settings(), "katex_node_bin", sys.executable)
    monkeypatch.setattr(get_settings(), "katex_cli_path", path)
    with pytest.raises(KatexUnavailable, match=match):
        await katex_cli.render(ITEM, timeout_ms=300)


async def test_absolute_and_relative_cli_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    assert katex_cli.cli_path() == katex_cli.BACKEND_DIR / "tools/katex-render/index.js"
    assert katex_cli.cli_path().is_file()
    monkeypatch.setattr(get_settings(), "katex_cli_path", "/opt/katex/index.js")
    assert str(katex_cli.cli_path()) == "/opt/katex/index.js"
