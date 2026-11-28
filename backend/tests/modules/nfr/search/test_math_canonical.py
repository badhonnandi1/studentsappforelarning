"""Maths canonical tokens (06 §C.1 step 7): equivalent LaTeX prints the same, sub-expressions
become tokens, and input the parser cannot read falls back to its cleaned text."""

from __future__ import annotations

import pytest

from app.modules.nfr.internal.search.math_canonical import canonical, segments, text_tokens, tokens

SAME = [
    ("x^2+2x+1", "1+2x+x^{2}"),
    (r"\dfrac{a}{b}", r"\frac{a}{b}"),
    (r"\tfrac{a}{b}", r"\frac{a}{b}"),
    (r"\mathrm{F} = m \cdot a", "ma=F"),
    (r"F = m \times a", "F=am"),
    (r"\left(a+b\right)^2", "(b+a)^{2}"),
    (r"\frac{1}{2}mv^2", r"\frac12 v^2 m"),
    (r"a\,b", "ba"),
    ("v = u + at", "u+at=v"),
    ("a+(b+c)", "(a+b)+c"),
    (r"\sqrt[3]{x}", r"\sqrt[3]{ x }"),
    ("a\u2212b", "a-b"),
    (r"x \le 2", r"x\leq 2"),
]
DIFFERENT = [("a-b", "b-a"), (r"\frac{a}{b}", r"\frac{b}{a}"), ("x^2", "x^3"), ("a<b", "b<a")]


@pytest.mark.parametrize(("left", "right"), SAME)
def test_equivalent_forms_print_the_same(left: str, right: str) -> None:
    assert canonical(left) == canonical(right)


@pytest.mark.parametrize(("left", "right"), DIFFERENT)
def test_different_maths_stays_different(left: str, right: str) -> None:
    assert canonical(left) != canonical(right)


def test_tokens_are_the_whole_then_each_compound_part() -> None:
    assert tokens("x^2+2x+1") == ["1+2*x+x^{2}", "x^{2}", "2*x"]
    assert tokens("x") == ["x"]
    assert tokens("") == []


def test_unreadable_input_falls_back_to_cleaned_text() -> None:
    assert canonical("}{ bad") == "}{bad"
    assert tokens("^") == ["^"]


def test_segments_and_text_tokens_find_inline_and_display_maths() -> None:
    text = r"বল $F=ma$, শক্তি $$E=mc^2$$ এবং \(a+b\) ও \[x^2\]"
    assert segments(text) == ["F=ma", "E=mc^2", "a+b", "x^2"]
    found = text_tokens(text)
    assert found[:2] == ["F=a*m", "a*m"]
    assert "c^{2}" in found
    assert text_tokens("কোনো গণিত নেই") == []


def test_division_roots_and_unclosed_groups() -> None:
    assert canonical("a/b c") == canonical("c a/b") == "\\frac{a}{b}*c"
    assert canonical("P=W/t") == canonical(r"P = \dfrac{W}{t}") == canonical(r"P=W\div t")
    assert canonical(r"\sqrt[3]{x}") == r"\sqrt[3]{x}"
    assert canonical("(a+b") == canonical("b+a") == "a+b"
