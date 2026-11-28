"""Search acceptance (06 §F.1 #6): on a 2,000-question fixture bank, at least 95 of the 100
fixture queries (Bangla, Banglish, misspelt, maths) return their expected item in the top 10.

The bank is the 100 hand-written targets in ``acceptance_queries.yaml`` plus 1,900 generated
distractors that reuse the targets' vocabulary and maths (Newton's laws, reflection, quadratics,
``(x+a)^2``, …), so a query must pick its target out of near misses. Documents go straight into
``platform.search_documents`` through ``nfr.index_documents``, the same write the QB indexer
makes. Ranking only reads that table, so publishing 2,000 questions first would test nothing
more. This checks ranking quality only; it makes no latency claim.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Final

import pytest
import yaml
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules import nfr
from tests.modules.nfr.search.test_query import CHAPTER, NOW, ROOT

pytestmark = [pytest.mark.db, pytest.mark.slow]
QUERIES: Final = yaml.safe_load((Path(__file__).parent / "acceptance_queries.yaml").read_text())
BANK_SIZE, TOP, NEEDED = 2_000, 10, 95
DISTRACTORS: Final = (
    "{a} kg ভরের বস্তুর ওপর {b} N বল প্রয়োগ করলে ত্বরণ কত? নিউটনের দ্বিতীয় সূত্র ব্যবহার করো।",
    "আলোর প্রতিফলনের সূত্র অনুযায়ী আপতন কোণ {a}° হলে প্রতিফলন কোণ কত?",
    "${a}x^2 + {b}x + {c} = 0$ সমীকরণের মূল নির্ণয় করো।",
    "${a}x + {b}y = {c}$ সরলরেখার ঢাল কত?",
    "{a} Ω রোধের মধ্য দিয়ে {b} A তড়িৎ প্রবাহিত হলে বিভব পার্থক্য কত?",
    "কোষ বিভাজনের {n} নম্বর ধাপে কোষের কী পরিবর্তন ঘটে?",
    "পর্যায় সারণির {a} নম্বর গ্রুপের মৌলগুলোর ধর্ম লেখো।",
    "{a} মোল পানিতে অণুর সংখ্যা কত?",
    "একটি বস্তুর বেগ {a} m/s থেকে {b} m/s হলে ত্বরণ নির্ণয় করো ({n})।",
    "$\\frac{{{a}}}{{{b}}} + \\frac{{{c}}}{{x}}$ এর মান নির্ণয় করো।",
    "তাপমাত্রা {a}°C থেকে {b}°C হলে তাপের পরিবর্তন নির্ণয় করো।",
    "উদ্ভিদের মূলের {n} নম্বর কাজটি ব্যাখ্যা করো।",
    "$\\sqrt{{{a}}} \\times \\sqrt{{{b}}}$ এর মান কত?",
    "শব্দের বেগ {a}0 m/s এবং কম্পাঙ্ক {b}0 Hz হলে তরঙ্গদৈর্ঘ্য নির্ণয় করো।",
    "${a}^{{{b}}}$ এর মান নির্ণয় করো।",
    "একটি ত্রিভুজের বাহু {a}, {b}, {c} সেমি হলে পরিসীমা কত?",
    "{a} গ্রাম ক্যালসিয়াম কার্বনেট থেকে কত গ্রাম কার্বন ডাই অক্সাইড পাওয়া যায়?",
    "চৌম্বক ক্ষেত্রে {a} A তড়িৎবাহী তারের ওপর বল নির্ণয় করো।",
    "$(x+{a})^2$ এর বিস্তৃতি লেখো।",
)


def _doc(text: str) -> nfr.SearchDoc:
    return nfr.SearchDoc(entity_id=uuid7(), lang="bn", texts=[text], node_ids=[ROOT, CHAPTER],
                         question_type="mcq_single",
                         metadata={"direct_node_ids": [str(CHAPTER)], "tags": []})  # fmt: skip


def distractors() -> list[nfr.SearchDoc]:
    per = (BANK_SIZE - len(QUERIES)) // len(DISTRACTORS)
    return [_doc(t.format(n=n + 1, a=n % 17 + 2, b=n % 13 + 3, c=n % 11 + 1))
            for t in DISTRACTORS for n in range(per)]  # fmt: skip


async def test_fixture_queries_find_their_item_in_the_top_10(session: AsyncSession) -> None:
    targets = [_doc(text) for _, text, _ in QUERIES]
    bank = targets + distractors()
    assert (len(QUERIES), len(bank)) == (100, BANK_SIZE)
    async with session.begin():
        for start in range(0, len(bank), 500):
            await nfr.index_documents(session, bank[start : start + 500], now=NOW)
    misses: list[tuple[str, str]] = []
    for (kind, _, query), target in zip(QUERIES, targets, strict=True):
        async with session.begin():
            page = await nfr.search_questions(session, nfr.SearchFilter(), query, limit=TOP)
        found: list[uuid.UUID] = [h.entity_id for h in page.hits]
        if target.entity_id not in found:
            misses.append((kind, query))
    assert len(QUERIES) - len(misses) >= NEEDED, misses
