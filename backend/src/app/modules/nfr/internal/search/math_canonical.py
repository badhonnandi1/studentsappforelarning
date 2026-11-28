"""LaTeX to canonical maths tokens for search (06 §C.1 step 7, NFR-04).

Styling and spacing commands go, ``\\dfrac`` becomes ``\\frac`` and ``\\cdot`` becomes ``*``. A
small recursive-descent parser reads sums, products (implicit too), powers, subscripts,
``\\frac``, ``\\sqrt``, groups and relations; operands of ``+``, ``*`` and ``=`` are sorted, so
``x^2+2x+1`` and ``1+2x+x^{2}`` print the same. The tokens are the canonical form of every
compound sub-expression; input the parser cannot read falls back to its cleaned text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

STYLE: Final = re.compile(r"\\(?:mathrm|mathbf|mathit|mathsf|text|textrm|operatorname|boldsymbol)")
DROP: Final = frozenset({r"\left", r"\right", r"\displaystyle", r"\textstyle", r"\quad",
                         r"\qquad", r"\,", r"\;", r"\:", r"\!", "\\ "})  # fmt: skip
SAME: Final = {r"\dfrac": r"\frac", r"\tfrac": r"\frac", r"\cdot": "*", r"\times": "*",
               r"\div": "/", r"\le": r"\leq", r"\ge": r"\geq", "\u2212": "-"}  # fmt: skip
TOKEN: Final = re.compile(r"\\[a-zA-Z]+|\\[,;:! ]|\d+(?:\.\d+)?|[a-zA-Z]|\S")
SEGMENT: Final = re.compile(r"\$\$(.+?)\$\$|\$(.+?)\$|\\\((.+?)\\\)|\\\[(.+?)\\\]", re.S)
MAX_TOKENS: Final = 64
COMMUTATIVE: Final = frozenset({"+", "*", "="})
OPEN_CLOSE: Final = {"{": "}", "(": ")", "[": "]"}
RELATIONS: Final = ("=", r"\leq", r"\geq", "<", ">")
ENDS: Final = frozenset({"+", "-", "}", ")", "]", *RELATIONS})


@dataclass(frozen=True)
class Node:
    op: str  # a leaf's text, or an operator: + * = ^ _ / neg frac sqrt
    args: tuple[Node, ...] = ()

    @property
    def leaf(self) -> bool:
        return not self.args


def clean(latex: str) -> list[str]:
    found = TOKEN.findall(STYLE.sub("", latex))
    return [SAME.get(t, t) for t in found if t not in DROP]


class _Parser:
    def __init__(self, tokens: list[str]) -> None:
        self.tokens, self.at = tokens, 0

    def peek(self) -> str | None:
        return self.tokens[self.at] if self.at < len(self.tokens) else None

    def take(self) -> str:
        self.at += 1
        return self.tokens[self.at - 1]

    def relation(self, stop: str | None = None) -> Node:
        sides = [self.sum(stop)]
        while self.peek() in RELATIONS:
            op = self.take()
            sides.append(self.sum(stop))
            if op != "=":
                return Node(op, (sides[0], sides[1]))
        return sides[0] if len(sides) == 1 else Node("=", tuple(sides))

    def sum(self, stop: str | None) -> Node:
        terms: list[Node] = []
        sign = "+"
        while True:
            if self.peek() in ("+", "-"):
                sign = "-" if self.take() == "-" else "+"
            term = self.product(stop)
            terms.append(Node("neg", (term,)) if sign == "-" else term)
            if self.peek() not in ("+", "-"):
                break
        return terms[0] if len(terms) == 1 else Node("+", tuple(terms))

    def product(self, stop: str | None) -> Node:
        factors = [self.power()]
        while (nxt := self.peek()) is not None and nxt not in ENDS and nxt != stop:
            if nxt == "*":
                self.take()
            elif nxt == "/":
                self.take()
                factors[-1] = Node("/", (factors[-1], self.power()))
                continue
            factors.append(self.power())
        return factors[0] if len(factors) == 1 else Node("*", tuple(factors))

    def power(self) -> Node:
        base = self.atom()
        while self.peek() in ("^", "_"):
            op = self.take()
            base = Node(op, (base, self.atom()))
        return base

    def group(self, opener: str) -> Node:
        inner = self.relation(OPEN_CLOSE[opener])
        if self.peek() == OPEN_CLOSE[opener]:
            self.take()
        return inner

    def argument(self) -> Node:
        """A command argument: ``\\frac12`` takes one digit per argument, as TeX does."""
        nxt = self.peek()
        if nxt is not None and nxt.isdigit() and len(nxt) > 1:
            self.tokens[self.at : self.at + 1] = [nxt[0], nxt[1:]]
        return self.atom()

    def atom(self) -> Node:
        if self.peek() is None:
            raise ValueError("unexpected end")
        tok = self.take()
        if tok in OPEN_CLOSE:  # the tree keeps the grouping; ``render`` adds what precedence needs
            return self.group(tok)
        if tok == r"\frac":
            return Node("frac", (self.argument(), self.argument()))
        if tok == r"\sqrt":
            index = self.group("[") if self.peek() == "[" and self.take() else None
            arg = self.argument()
            return Node("sqrt", (arg,) if index is None else (arg, index))
        if tok in ("}", ")", "]", "^", "_"):
            raise ValueError(f"unexpected {tok}")
        return Node(tok)


def _wrap(node: Node) -> str:
    text = render(node)
    return text if node.leaf or node.op in ("frac", "sqrt") else f"({text})"


def render(node: Node) -> str:
    if node.leaf:
        return node.op
    if node.op in COMMUTATIVE:
        parts = sorted((_wrap(a) if node.op == "*" and a.op == "+" else render(a))
                       for a in _flat(node))  # fmt: skip
        return node.op.join(parts)
    if node.op == "neg":
        return "-" + _wrap(node.args[0])
    if node.op in ("^", "_"):
        return f"{_wrap(node.args[0])}{node.op}{{{render(node.args[1])}}}"
    if node.op == "/":
        return f"{_wrap(node.args[0])}/{_wrap(node.args[1])}"
    if node.op == "sqrt" and len(node.args) == 2:
        return f"\\sqrt[{render(node.args[1])}]{{{render(node.args[0])}}}"
    args = "".join(f"{{{render(a)}}}" for a in node.args)
    return f"\\{node.op}{args}" if node.op in ("frac", "sqrt") else f"{node.op}{args}"


def _flat(node: Node) -> list[Node]:
    """``a+(b+c)`` and ``(a+b)+c`` alike: nested same-operator nodes merge."""
    out: list[Node] = []
    for arg in node.args:
        out.extend(_flat(arg) if arg.op == node.op else [arg])
    return out


def _subtrees(node: Node) -> list[Node]:
    return [node, *(n for arg in node.args for n in _subtrees(arg))]


def _parse(cleaned: list[str]) -> Node | None:
    try:
        parser = _Parser(cleaned)
        tree = parser.relation()
    except (ValueError, IndexError):
        return None
    return tree if parser.peek() is None else None


def canonical(latex: str) -> str:
    tree = _parse(cleaned := clean(latex))
    return "".join(cleaned) if tree is None else render(tree)


def tokens(latex: str) -> list[str]:
    """The whole canonical form first, then each compound sub-expression (deduplicated)."""
    cleaned = clean(latex)
    if not cleaned:
        return []
    tree = _parse(cleaned)
    if tree is None:
        return ["".join(cleaned)]
    found = [render(n) for n in _subtrees(tree) if not n.leaf or n is tree]
    return list(dict.fromkeys(found))[:MAX_TOKENS]


def segments(text: str) -> list[str]:
    """The maths in a content text: ``$…$``, ``$$…$$``, ``\\(…\\)`` and ``\\[…\\]``."""
    return [next(g for g in m.groups() if g is not None) for m in SEGMENT.finditer(text)]


def text_tokens(text: str) -> list[str]:
    found = [token for segment in segments(text) for token in tokens(segment)]
    return list(dict.fromkeys(found))[: MAX_TOKENS * 4]
