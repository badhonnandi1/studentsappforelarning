"""The dev question bank (06 §C.1 step 11): 200 sample questions, 20 of each of the 10 types.

Deterministic SSC Physics items in Bangla, with English on every fourth auto-scored item and
TeX in most bodies, options and explanations. They are samples for local work and tests, not
content: the numbers vary by item, so every body is distinct. ``entered_key`` is what a second
reviewer types in blind verification (the author's key, or ``{"confirm": true}`` for written
types). Used by ``scripts.seed_bank``.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any, Final

from app.modules.qb.contracts.authoring import QuestionIn
from app.modules.qb.contracts.question_types import QUESTION_TYPES, WRITTEN_TYPES

PER_TYPE: Final = 20
TAG: Final = "dev-bank"
LABELS: Final = ("ka", "kha", "ga", "gha")
STATEMENTS: Final = (
    ("বলের একক নিউটন", "কাজের একক ওয়াট", "চাপের একক প্যাসকেল"),
    ("$(1+x)^2 = 1 + 2x + x^2$", "শব্দ একটি যান্ত্রিক তরঙ্গ", "আলো তড়িৎচৌম্বক তরঙ্গ"),
    ("$v = u + at$ গতির সমীকরণ", "ভর একটি ভেক্টর রাশি", "ত্বরণের একক $m/s^2$"),
    ("ঘর্ষণ গতির বিরোধিতা করে", "স্থির তড়িৎ চার্জ জমা হয়ে তৈরি হয়", "লেন্স আলোর প্রতিফলন ঘটায়"),
)
# For each statement set: which of i, ii, iii are true, and the option that says exactly that.
MULTI_KEY: Final = ("kha", "gha", "kha", "ka")
MULTI_OPTIONS: Final = ("i ও ii", "i ও iii", "ii ও iii", "i, ii ও iii")
PAIRS: Final = (
    ("বল", "নিউটন"), ("কাজ", "জুল"), ("ক্ষমতা", "ওয়াট"), ("চাপ", "প্যাসকেল"),
    ("আধান", "কুলম্ব"), ("বিভব", "ভোল্ট"),
)  # fmt: skip


def _opts(texts: list[str]) -> list[dict[str, str]]:
    return [{"label": label, "text": t} for label, t in zip(LABELS, texts, strict=True)]


def _rotate(n: int, right: str, wrong: list[str]) -> tuple[list[str], str]:
    """Put the right answer at position ``n % 4`` and return the texts and its label."""
    texts = list(wrong)
    texts.insert(n % 4, right)
    return texts, LABELS[n % 4]


def _mcq_single(n: int, a: int, b: int) -> dict[str, Any]:
    texts, label = _rotate(
        n, f"${a * b}$ N", [f"${a + b}$ N", f"${a * b + 2}$ N", f"${2 * a * b}$ N"]
    )
    bn = {
        "body": f"{a} kg ভরের বস্তুর ত্বরণ ${b}\\,m/s^2$ হলে বস্তুটির ওপর প্রযুক্ত বল কত?",
        "options": _opts(texts),
        "explanation": f"নিউটনের দ্বিতীয় সূত্র: $F = ma = {a * b}$ N",
    }
    en = {
        "body": f"A {a} kg body accelerates at ${b}\\,m/s^2$. What force acts on it?",
        "options": _opts(texts),
        "explanation": f"Newton's second law: $F = ma = {a * b}$ N",
    }
    return {"answer_key": {"correct": [label]}, "content": _langs(n, bn, en)}  # fmt: skip


def _mcq_multi(n: int, a: int, b: int) -> dict[str, Any]:
    del a, b
    i, ii, iii = STATEMENTS[n % 4]
    body = f"{n + 1}. লক্ষ করো:\ni. {i}\nii. {ii}\niii. {iii}\nনিচের কোনটি সঠিক?"
    return {"answer_key": {"correct": [MULTI_KEY[n % 4]]},
            "content": {"bn": {"body": body, "options": _opts(list(MULTI_OPTIONS))}}}  # fmt: skip


def _mcq_stimulus(n: int, a: int, b: int) -> dict[str, Any]:
    texts, label = _rotate(n, f"${a * b}\\,m/s$", [f"${a + b}\\,m/s$", f"${a}\\,m/s$",
                                                  f"${a * b * b}\\,m/s$"])  # fmt: skip
    bn = {"stimulus": f"একটি গাড়ি স্থির অবস্থা থেকে ${a}\\,m/s^2$ সুষম ত্বরণে চলতে শুরু করে।",
          "body": f"{b} s পরে গাড়িটির বেগ কত?", "options": _opts(texts),
          "explanation": f"$v = u + at = 0 + {a} \\times {b} = {a * b}$"}  # fmt: skip
    return {"answer_key": {"correct": [label]}, "content": {"bn": bn}}


def _part(i: int, marks: int, prompt: str, answer: str) -> dict[str, Any]:
    points = [marks] if marks < 3 else [marks - 1, 1]
    return {"label": "কখগঘ"[i], "ordinal": i + 1, "marks": marks, "prompt_bn": prompt,
            "model_answer_bn": answer,
            "rubric": [{"ordinal": j + 1, "description_bn": f"ধাপ {j + 1}", "marks": m}
                       for j, m in enumerate(points)]}  # fmt: skip


def _cq(n: int, a: int, b: int) -> dict[str, Any]:
    body = f"{a} kg ভরের একটি বস্তু ${b}\\,m/s$ বেগে চলছিল। ঘর্ষণে বস্তুটি {b} s এ থেমে যায়।"
    parts = [_part(0, 1, "ভরবেগ কাকে বলে?", "ভর ও বেগের গুণফল"),
             _part(1, 2, "ঘর্ষণ কেন গতির বিরোধী?", "পৃষ্ঠের অসমতার কারণে"),
             _part(2, 3, "বস্তুটির মন্দন নির্ণয় করো।", f"$a = v/t = {b}/{b} = 1\\,m/s^2$"),
             _part(3, 4, "ঘর্ষণ বল ও কাজের সম্পর্ক বিশ্লেষণ করো।",
                   f"$W = \\frac{{1}}{{2}}mv^2 = {Decimal(a * b * b) / 2}$ J")]  # fmt: skip
    del n
    return {"answer_key": {}, "marks": 10, "content": {"bn": {"body": body}}, "subparts": parts}


def _short(n: int, a: int, b: int) -> dict[str, Any]:
    del n, b
    part = _part(0, 2, f"{a} N বলের সংজ্ঞা দাও।", "যে বল 1 kg ভরে $1\\,m/s^2$ ত্বরণ সৃষ্টি করে")
    return {"answer_key": {}, "marks": 2, "content": {"bn": {"body": f"বল ({a} N) কী?"}},
            "subparts": [part]}  # fmt: skip


def _essay(n: int, a: int, b: int) -> dict[str, Any]:
    del b
    part = _part(0, 5, "নিউটনের গতিসূত্রগুলো উদাহরণসহ ব্যাখ্যা করো।", "তিনটি সূত্র ও উদাহরণ")
    body = f"দৈনন্দিন জীবনে নিউটনের গতিসূত্রের প্রয়োগ লেখো ({n + 1}, {a} টি উদাহরণ)।"
    return {"answer_key": {}, "marks": 5, "content": {"bn": {"body": body}}, "subparts": [part]}


def _fill_in(n: int, a: int, b: int) -> dict[str, Any]:
    del n
    body = f"একটি বস্তু প্রথম সেকেন্ডে {a} m এবং পরের সেকেন্ডে {b} m চলে। মোট দূরত্ব ___ m।"
    return {"answer_key": {"blanks": [[str(a + b)]]}, "content": {"bn": {"body": body}}}


def _true_false(n: int, a: int, b: int) -> dict[str, Any]:
    told = a * b if n % 2 else a * b + 1
    body = f"{a} kg ভরের বস্তুর ত্বরণ ${b}\\,m/s^2$ হলে বল ${told}$ N।"
    bn = {"body": body, "explanation": f"$F = ma = {a * b}$ N"}
    return {"answer_key": {"correct": bool(n % 2)}, "content": {"bn": bn}}


def _matching(n: int, a: int, b: int) -> dict[str, Any]:
    del a, b
    chosen = [PAIRS[(n + k) % len(PAIRS)] for k in range(3)]
    order = [chosen[(k + n) % 3] for k in range(3)]  # the right column in another order
    left = [{"label": "abc"[k], "text": q, "column": "left"} for k, (q, _) in enumerate(chosen)]
    right = [{"label": str(k + 1), "text": u, "column": "right"} for k, (_, u) in enumerate(order)]
    pairs = {"abc"[k]: str(order.index(chosen[k]) + 1) for k in range(3)}
    body = f"রাশির সাথে এককের মিল করো ({n + 1})।"
    return {"answer_key": {"pairs": pairs}, "content": {"bn": {"body": body,
                                                              "options": left + right}}}  # fmt: skip


def _numeric(n: int, a: int, b: int) -> dict[str, Any]:
    value = Decimal(a * b * b) / 2
    bn = {
        "body": f"{a} kg ভরের বস্তু ${b}\\,m/s$ বেগে চললে গতিশক্তি কত জুল?",
        "explanation": f"$E_k = \\frac{{1}}{{2}}mv^2 = {value}$ J",
    }
    en = {
        "body": f"A {a} kg body moves at ${b}\\,m/s$. Find its kinetic energy in joules.",
        "explanation": f"$E_k = \\frac{{1}}{{2}}mv^2 = {value}$ J",
    }
    key = {"value": str(value), "tolerance_abs": "0.01"}
    return {"answer_key": key, "content": _langs(n, bn, en)}  # fmt: skip


def _langs(n: int, bn: dict[str, Any], en: dict[str, Any]) -> dict[str, Any]:
    return {"bn": bn, "en": en} if n % 4 == 0 else {"bn": bn}


BUILDERS: Final = {
    "mcq_single": _mcq_single, "mcq_multi_statement": _mcq_multi,
    "mcq_stimulus": _mcq_stimulus, "cq": _cq, "short": _short, "essay": _essay,
    "fill_in": _fill_in, "true_false": _true_false, "matching": _matching, "numeric": _numeric,
}  # fmt: skip
if set(BUILDERS) != QUESTION_TYPES:  # pragma: no cover - a new type needs a builder
    raise RuntimeError("dev_bank needs a builder for every question type")


def items(chapters: list[uuid.UUID]) -> list[QuestionIn]:
    """``PER_TYPE`` questions of every type, spread over ``chapters`` in turn."""
    out: list[QuestionIn] = []
    for qtype, build in BUILDERS.items():
        for n in range(PER_TYPE):
            node = chapters[(len(out)) % len(chapters)]
            version = build(n, n + 2, n + 3) | {
                "tags": [TAG, qtype], "difficulty_author": n % 5 + 1,
                "source": {"kind": "original"}}  # fmt: skip
            out.append(QuestionIn.model_validate({
                "type": qtype, "source_rights": "own", "node_ids": [node],
                "primary_node_id": node, "version": version}))  # fmt: skip
    return out


def entered_key(item: QuestionIn) -> dict[str, Any]:
    if item.type in WRITTEN_TYPES:
        return {"confirm": True}
    return dict(item.version.answer_key)
