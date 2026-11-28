"""**[Rule]** XP for one answer (v2 §5.1, 07 §C.6): a pure function of the context and rules.

- Practice answers only (Learn, Test and self-marked written); exam answers earn exam XP (B5).
- Attempted +2 and correct +3, unless another answer to the question within 24 h of this one
  earned attempt XP (``repeat``, decided by the caller from the ledger): then neither, flagged.
- Mistake cleared +5, once per question (the key), whenever the notebook clears.
- Self-marked: attempt XP only. AI-generated items: none here (completion XP, B7).
- Rapid guess: time below max(3 s, 15% of the estimate) is flagged; XP is still awarded.
- All three are capped answer XP (§C.6.2), in the order attempted, correct, cleared.
"""

from __future__ import annotations

from app.modules.gam.contracts import reward_keys
from app.modules.gam.contracts.rewards import AnswerRewardContext, Flag, RewardIntent
from app.modules.gam.internal.engine.rules import RuleSet

PRACTICE = frozenset({"practice_learn", "practice_test", "written_self"})


def is_rapid(ctx: AnswerRewardContext, rules: RuleSet) -> bool:
    guess = rules.rapid_guess
    estimate_s = (ctx.time_estimate_s or 0) * guess.fraction_of_estimate
    return ctx.time_spent_ms < 1000 * max(guess.min_seconds, estimate_s)


def compute_answer_rewards(
    ctx: AnswerRewardContext, rules: RuleSet, *, repeat: bool
) -> tuple[list[RewardIntent], frozenset[Flag]]:
    flags: set[Flag] = {"rapid_guess"} if is_rapid(ctx, rules) else set()
    if ctx.context not in PRACTICE or ctx.is_ai_item:
        return [], frozenset(flags)
    xp, intents = rules.xp, []
    self_marked = ctx.scoring_source == "self"
    if repeat:
        flags.add("repeat_suppressed")
    else:
        intents.append(RewardIntent("answer_attempted", xp.answer_attempted,
                                    reward_keys.answer_attempted(ctx.answer_id), "answer",
                                    ctx.answer_id, capped=True))  # fmt: skip
        if ctx.is_correct is True and not self_marked:
            intents.append(RewardIntent("answer_correct", xp.answer_correct,
                                        reward_keys.answer_correct(ctx.answer_id), "answer",
                                        ctx.answer_id, capped=True))  # fmt: skip
    if ctx.notebook_transition == "cleared" and not self_marked:
        intents.append(RewardIntent("mistake_cleared", xp.mistake_cleared,
                                    reward_keys.mistake_cleared(ctx.question_id), "question",
                                    ctx.question_id, capped=True))  # fmt: skip
    return intents, frozenset(flags)


def apply_cap(intents: list[RewardIntent], already: int, cap: int) -> list[RewardIntent]:
    """Split ``max(0, min(X, cap - already))`` over the capped intents in order; uncapped
    intents pass through; zero amounts are dropped."""
    room = max(0, cap - already)
    out: list[RewardIntent] = []
    for intent in intents:
        amount = intent.amount
        if intent.capped:
            amount, room = min(amount, room), room - min(amount, room)
        if amount:
            out.append(intent if amount == intent.amount else _with(intent, amount))
    return out


def _with(intent: RewardIntent, amount: int) -> RewardIntent:
    return RewardIntent(intent.reason_code, amount, intent.key, intent.source_type,
                        intent.source_id, intent.capped, intent.kind)  # fmt: skip
