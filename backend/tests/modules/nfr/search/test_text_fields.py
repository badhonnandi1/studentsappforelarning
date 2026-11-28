"""Search text fields (06 §E): Bangla folding, Banglish romanisation, digits, markup removal."""

from __future__ import annotations

import pytest

from app.modules.nfr.internal.search import text_fields
from app.shared import bangla_text


@pytest.mark.parametrize(("left", "right"), [
    ("নিরীক্ষা", "নিরিক্ষা"),  # ি/ী
    ("সূত্র", "সুত্র"),  # ু/ূ
    ("কারণ", "কারন"),  # ণ/ন
    ("শক্তি", "সক্তি"),  # শ/স
    ("ষড়ভুজ", "সড়ভুজ"),  # ষ/স
])  # fmt: skip
def test_folding_merges_common_spelling_variants(left: str, right: str) -> None:
    assert text_fields.fields([left]).folded == text_fields.fields([right]).folded


def test_banglish_query_matches_the_bangla_romanisation() -> None:
    bangla = text_fields.banglish("নিউটনের সূত্র")
    latin = text_fields.banglish("nioton er sutro")
    assert bangla.replace(" ", "") == latin.replace(" ", "")
    assert text_fields.banglish("niuton") == text_fields.banglish("নিউটন")


@pytest.mark.parametrize(("word", "latin"), [
    ("সূত্র", "sutro"), ("নিউটন", "niuton"), ("বল", "bol"), ("গতি", "goti"),
    ("বিদ্যুৎ", "bidjut"), ("রসায়ন", "rosayon"),
])  # fmt: skip
def test_romanisation_keeps_inherent_vowels(word: str, latin: str) -> None:
    assert text_fields.romanise(word) == latin


def test_bangla_digits_normalise_to_ascii() -> None:
    assert "123" in text_fields.fields(["১২৩ টাকা"]).lexemes
    assert bangla_text.fold("১২৩") == bangla_text.fold("123")


def test_maths_and_html_are_taken_out_and_both_forms_are_lexemes() -> None:
    f = text_fields.fields(["<b>নিউটনের</b> সূত্র $F=ma$", "", "Force"])
    assert "F=ma" not in f.folded
    assert "<b>" not in f.folded
    assert {"নিউটনের", "সূত্র", "সুত্র", "force"} <= set(f.lexemes)


def test_tsquery_quotes_each_word() -> None:
    assert text_fields.tsquery(["it's", "a\\b"]) == "'it''s' | 'a\\\\b'"
