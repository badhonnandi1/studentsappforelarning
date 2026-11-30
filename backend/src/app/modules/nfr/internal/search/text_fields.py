"""The text columns of a search document, and the same forms of a query (06 §C.1 step 7).

- ``lexemes``: the words, normalised and folded (``shared.bangla_text``), for the ``simple``
  tsvector. They are built here and stored with ``array_to_tsvector``, so Postgres's parser
  and locale never split a Bangla word at a vowel sign.
- ``folded``: the folded text, for trigram matching of misspelt Bangla (ি/ী, ু/ূ, ণ/ন, শ/ষ/স).
- ``banglish``: Bangla romanised, then folded with the Banglish rules plus ``o``→``u`` and
  ``e``→``i`` (learners write নিউটন as "nioton" or "niuton"), so a Latin-script query matches
  by trigram. English words go through the same fold.

Maths (``$…$``) and HTML tags are taken out of the text first; maths has its own tokens.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from app.shared import bangla_text

MATH: Final = re.compile(r"\$\$.+?\$\$|\$.+?\$|\\\(.+?\\\)|\\\[.+?\\\]", re.S)
TAGS: Final = re.compile(r"<[^>]{0,200}>")
WORD: Final = re.compile(r"[\wঀ-৿]+")
MAX_LEXEMES: Final = 2000
HASANT, NUKTA = "্", "়"
VOWELS: Final = {"অ": "o", "আ": "a", "ই": "i", "ঈ": "i", "উ": "u", "ঊ": "u", "ঋ": "ri",
                 "এ": "e", "ঐ": "oi", "ও": "o", "ঔ": "ou"}  # fmt: skip
SIGNS: Final = {"া": "a", "ি": "i", "ী": "i", "ু": "u", "ূ": "u", "ৃ": "ri", "ে": "e",
                "ৈ": "oi", "ো": "o", "ৌ": "ou"}  # fmt: skip
CONSONANTS: Final = dict(zip(
    "কখগঘঙচছজঝঞটঠডঢণতথদধনপফবভমযরলশষসহ",
    ["k", "kh", "g", "gh", "ng", "ch", "chh", "j", "jh", "n", "t", "th", "d", "dh", "n", "t", "th", "d", "dh", "n", "p", "ph", "b", "bh", "m", "j", "r", "l", "sh", "sh", "s", "h"],
    strict=True,
))  # fmt: skip
NUKTA_FORMS: Final = {"ড": "r", "ঢ": "rh", "য": "y"}
MARKS: Final = {"ং": "ng", "ঃ": "h", "ঁ": "", "ৎ": "t"}
VOWEL_MERGE: Final = str.maketrans({"o": "u", "e": "i"})


def plain(text: str) -> str:
    return TAGS.sub(" ", MATH.sub(" ", text))


def _consonant(word: str, i: int) -> tuple[str, int]:
    """The consonant at ``i`` (with a nukta) and the index after it."""
    if i + 1 < len(word) and word[i + 1] == NUKTA:
        return NUKTA_FORMS.get(word[i], CONSONANTS[word[i]]), i + 2
    return CONSONANTS[word[i]], i + 1


def romanise_word(word: str) -> str:
    """One Bangla word in Latin letters, with the inherent ``o`` between consonants and after a
    word-final conjunct ("সূত্র" → "sutro", "নিউটন" → "niuton")."""
    out: list[str] = []
    i, conjunct = 0, False
    while i < len(word):
        ch = word[i]
        if ch in CONSONANTS:
            sound, i = _consonant(word, i)
            out.append(sound)
            nxt = word[i] if i < len(word) else ""
            if nxt == HASANT:
                i, conjunct = i + 1, True
                continue
            if nxt in CONSONANTS or (not nxt and conjunct):
                out.append("o")
            conjunct = False
            continue
        out.append(VOWELS.get(ch) or SIGNS.get(ch) or MARKS.get(ch, ch))
        i += 1
    return "".join(out)


def romanise(text: str) -> str:
    return WORD.sub(lambda m: romanise_word(m.group()) if bangla_text.is_bangla(m.group())
                    else m.group(), bangla_text.normalise(text))  # fmt: skip


def banglish(text: str) -> str:
    return bangla_text.fold_banglish(romanise(text)).translate(VOWEL_MERGE)


def lexemes(text: str) -> list[str]:
    words = WORD.findall(bangla_text.normalise(text)) + WORD.findall(bangla_text.fold(text))
    return list(dict.fromkeys(words))[:MAX_LEXEMES]


@dataclass(frozen=True)
class TextFields:
    lexemes: list[str]
    folded: str
    banglish: str


def fields(texts: list[str]) -> TextFields:
    text = plain(" ".join(t for t in texts if t))
    return TextFields(lexemes(text), bangla_text.fold(text), banglish(text))


def tsquery(words: list[str]) -> str:
    """An OR ``tsquery`` of exact lexemes, cast in SQL with ``CAST(:q AS tsquery)``."""
    quoted = ("'" + w.replace("\\", "\\\\").replace("'", "''") + "'" for w in words)
    return " | ".join(quoted)
