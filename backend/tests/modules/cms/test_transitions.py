"""The workflow state machine table (06 §C.4)."""

from __future__ import annotations

import itertools

import pytest

from app.core.errors import ConflictError, ForbiddenError
from app.modules.cms.internal.services import transitions

STATES = (None, "draft", "in_review", "verified", "published", "retired")


@pytest.mark.parametrize(("current", "to"), list(itertools.product(STATES, STATES[1:])))
def test_every_pair(current: str | None, to: str) -> None:
    permission = transitions.ALLOWED.get((current, to))
    if permission is None:
        with pytest.raises(ConflictError) as exc:
            transitions.required_permission(current, to)
        assert exc.value.code == "invalid_transition"
        assert exc.value.details == {"from": current, "to": to}
        return
    assert transitions.assert_transition(current, to, {permission}) == permission
    with pytest.raises(ForbiddenError):
        transitions.assert_transition(current, to, set())


def test_table() -> None:
    assert transitions.ALLOWED == {
        (None, "draft"): "content.author", ("draft", "in_review"): "content.author",
        ("in_review", "verified"): "content.verify", ("in_review", "draft"): "content.verify",
        ("verified", "published"): "content.publish",
        ("published", "retired"): "content.publish",
    }  # fmt: skip
