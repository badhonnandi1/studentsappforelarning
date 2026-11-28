"""Every route (B1 to B3) against {anonymous, student, other student, staff without permission, staff with
permission} (05 §E). The table must name every route, so a new route fails here until it is
classified. "Allowed" means the auth gate let the call through: any status but 401 and 403
(a 422 for an empty body proves the gate passed, since auth dependencies run first)."""

from __future__ import annotations

import uuid
from typing import Literal

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from scripts.export_openapi import document
from tests.support.full_app import (
    OTHER_STUDENT,
    STAFF_NO_GRANT,
    STUDENT,
    staff_header,
    student_session,
)

pytestmark = [pytest.mark.api, pytest.mark.db]
Kind = Literal["public", "user", "owned", "staff"]
P: Kind = "public"
U: Kind = "user"
OWN: Kind = "owned"
S: Kind = "staff"
ROUTES: dict[str, Kind] = {
    "GET /livez": P, "GET /readyz": P,
    "POST /v1/auth/otp/send": P, "POST /v1/auth/otp/verify": P, "POST /v1/auth/refresh": P,
    "POST /v1/auth/sign-up/complete": P, "POST /v1/auth/social/nonce": P,
    "POST /v1/auth/social/{provider}": P, "GET /v1/auth/social/facebook/deletion-status/{code}": P,
    "POST /v1/webhooks/facebook/data-deletion": P, "POST /v1/webhooks/facebook/deauthorize": P,
    "GET /v1/admin/auth/sso/start": P, "GET /v1/admin/auth/sso/callback": P,
    "GET /v1/config/client": P, "GET /v1/consent-documents/{version}": P,
    "GET /v1/reference/districts": P, "GET /v1/reference/institutions": P,
    "POST /v1/auth/logout": U, "POST /v1/auth/step-up": U, "POST /v1/auth/step-up/send": U,
    "GET /v1/me": U, "PATCH /v1/me": U, "POST /v1/me/phone": U,
    "GET /v1/me/profile": U, "PUT /v1/me/profile": U, "POST /v1/me/profile/photo": U,
    "GET /v1/me/privacy": U, "PUT /v1/me/privacy": U,
    "POST /v1/me/consent/guardian/start": U, "POST /v1/me/consent/guardian/confirm": U,
    "GET /v1/me/identities": U, "POST /v1/me/identities/{provider}": U,
    "DELETE /v1/me/identities/{provider}": U, "GET /v1/me/sessions": U,
    "DELETE /v1/me/sessions/{session_id}": OWN,
    "GET /v1/me/enrolments": U, "POST /v1/me/enrolments": U,
    "PATCH /v1/me/enrolments/{enrolment_id}": OWN,
    "POST /v1/reports": U, "GET /v1/uploads/{purpose}/presign": U,
    "GET /v1/admin/audit-log": S, "PUT /v1/admin/runtime-config/{key}": S,
    "POST /v1/admin/role-grants": S, "DELETE /v1/admin/role-grants/{grant_id}": S,
    "GET /v1/admin/moderation/reports": S,
    "POST /v1/admin/moderation/reports/{report_id}:resolve": S,
    "POST /v1/admin/moderation/restrictions": S,
    "DELETE /v1/admin/moderation/restrictions/{restriction_id}": S,
    "GET /v1/admin/moderation/terms": S, "POST /v1/admin/moderation/terms": S,
    "DELETE /v1/admin/moderation/terms/{term_id}": S,
    "GET /v1/tracks": P, "GET /v1/tracks/{track_id}/syllabus-versions": P,
    "GET /v1/tracks/{track_id}/exam-dates": P, "GET /v1/syllabus-versions/{version_id}/tree": P,
    "GET /v1/nodes/{node_id}": P,
    "GET /v1/admin/tracks": S, "POST /v1/admin/tracks": S, "PATCH /v1/admin/tracks/{track_id}": S,
    "PUT /v1/admin/tracks/{track_id}/exam-dates/{year}": S,
    "POST /v1/admin/syllabus-versions": S, "PATCH /v1/admin/syllabus-versions/{version_id}": S,
    "GET /v1/admin/syllabus-versions/{version_id}/tree": S,
    "POST /v1/admin/nodes": S, "PATCH /v1/admin/nodes/{node_id}": S,
    "POST /v1/admin/papers": S, "PATCH /v1/admin/papers/{paper_id}": S,
    "POST /v1/admin/concept-notes": S, "PATCH /v1/admin/concept-notes/{note_id}": S,
    "POST /v1/admin/questions": S, "GET /v1/admin/questions/{question_id}": S,
    "GET /v1/admin/questions": S, "POST /v1/admin/questions:bulk": S,
    "PUT /v1/admin/questions/{question_id}/draft": S,
    "POST /v1/admin/questions/{question_id}/versions": S,
    "POST /v1/admin/questions/{question_id}:preview": S,
    "POST /v1/admin/questions/{question_id}:submit-review": S,
    "POST /v1/admin/question-versions/{version_id}/verifications": S,
    "POST /v1/admin/question-versions/{version_id}:publish": S,
    "POST /v1/admin/question-versions/{version_id}:retire": S,
    "GET /v1/admin/assignments": S, "POST /v1/admin/assignments": S,
    "POST /v1/admin/imports": S, "GET /v1/admin/imports/{import_id}": S,
    "POST /v1/admin/imports/{import_id}:commit": S, "POST /v1/admin/nodes:import": S,
    "GET /v1/admin/error-reports": S, "POST /v1/admin/error-reports/{report_id}:triage": S,
    "POST /v1/admin/error-reports/{report_id}:resolve": S,
    "GET /v1/admin/corrections/{correction_id}": S,
    "POST /v1/admin/questions/{question_id}/media": S,
    "GET /v1/products": P, "GET /v1/me/entitlements": U, "POST /v1/me/trials": U,
    "POST /v1/practice/sessions": U, "GET /v1/practice/sessions/{session_id}": U,
    "POST /v1/practice/sessions/{session_id}:abandon": U,
    "POST /v1/practice/sessions/{session_id}:complete": U,
    "GET /v1/home": U, "GET /v1/papers": U, "GET /v1/papers/{paper_id}": U,
    "GET /v1/concept-notes/{note_id}": U,
    "POST /v1/practice/sessions/{session_id}/answers": U, "POST /v1/practice/answers:sync": U,
    "POST /v1/practice/answers/{answer_id}/self-mark": U,
    "GET /v1/progress/dashboard": U, "GET /v1/progress/weak-areas": U,
    "GET /v1/rewards/summary": U, "PUT /v1/rewards/daily-goal": U, "GET /v1/rewards/history": U,
    "GET /v1/leaderboards": U, "GET /v1/friends": U, "GET /v1/friends/code": U,
    "POST /v1/friends/code:rotate": U, "POST /v1/friends": U, "DELETE /v1/friends/{user_id}": U,
    "POST /v1/admin/products": S, "PATCH /v1/admin/products/{product_id}": S,
    "POST /v1/admin/quota-policies": S, "PATCH /v1/admin/quota-policies/{policy_id}": S,
    "GET /v1/notifications": U, "POST /v1/notifications:mark-read": U,
    "POST /v1/push-tokens": U, "DELETE /v1/push-tokens/{token_id}": U,
    "GET /v1/notification-preferences": U, "PUT /v1/notification-preferences": U,
    "GET /v1/countdowns": U,
    "GET /v1/practice/mistakes": U, "GET /v1/practice/bookmark-folders": U,
    "POST /v1/practice/bookmark-folders": U, "PATCH /v1/practice/bookmark-folders/{folder_id}": U,
    "DELETE /v1/practice/bookmark-folders/{folder_id}": U, "GET /v1/practice/bookmarks": U,
    "PUT /v1/practice/bookmarks/{question_id}": U, "DELETE /v1/practice/bookmarks/{question_id}": U,
    "PUT /v1/practice/notes/{question_id}": U, "DELETE /v1/practice/notes/{question_id}": U,
    "POST /v1/questions/{question_id}/error-reports": U,
    "POST /v1/events:batch": U,
    "POST /v1/admin/templates": S, "PATCH /v1/admin/templates/{code}": S,
    "GET /v1/admin/gam/flags": S, "POST /v1/admin/gam/flags/{user_id}:decide": S,
    "POST /v1/admin/gam/rules": S, "POST /v1/admin/gam/boards:rebuild": S,
}  # fmt: skip
PARAMS = {"provider": "google", "code": "abc123", "version": "2026-11-v1", "key": "kill.tutor",
          "purpose": "profile_photo", "grant_id": str(uuid.uuid4()),
          "report_id": str(uuid.uuid4()), "restriction_id": str(uuid.uuid4()),
          "term_id": str(uuid.uuid4()), "track_id": str(uuid.uuid4()), "token_id": str(uuid.uuid4()),
          "version_id": str(uuid.uuid4()), "node_id": str(uuid.uuid4()), "year": "2027",
          "enrolment_id": str(uuid.uuid4()), "paper_id": str(uuid.uuid4()),
          "user_id": str(uuid.uuid4()),
          "note_id": str(uuid.uuid4()), "question_id": str(uuid.uuid4()),
          "import_id": str(uuid.uuid4()), "product_id": str(uuid.uuid4()),
          "policy_id": str(uuid.uuid4()), "session_id": str(uuid.uuid4()),
          "folder_id": str(uuid.uuid4()), "correction_id": str(uuid.uuid4()),
          "answer_id": str(uuid.uuid4())}  # fmt: skip
# A 403 with one of these codes comes from a check after the auth gate, so the gate passed.
AFTER_GATE = frozenset({"step_up_required", "phone_required"})


def denied(response: httpx.Response) -> bool:
    if response.status_code == 401:
        return True
    if response.status_code != 403:
        return False
    return response.json()["error"]["code"] not in AFTER_GATE


def test_every_route_is_classified() -> None:
    served = {f"{m.upper()} {path}" for path, ops in document()["paths"].items() for m in ops}
    assert served == set(ROUTES)


async def call(
    api: httpx.AsyncClient, route: str, headers: dict[str, str], **params: str
) -> httpx.Response:
    method, template = route.split(" ", 1)
    path = template.format(**{**PARAMS, **params})
    body: dict[str, str] | None = None if method in ("GET", "DELETE") else {}
    return await api.request(method, path, json=body, headers=headers)


@pytest.mark.parametrize("route", sorted(ROUTES))
async def test_route_matrix(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, route: str
) -> None:
    kind, now = ROUTES[route], clock.now()
    own, own_sid = await student_session(session, STUDENT, now)
    other, _ = await student_session(session, OTHER_STUDENT, now)
    sid = {"session_id": str(own_sid)}
    cells = {
        "anonymous": await call(api, route, {}, **sid),
        "other student": await call(api, route, other, **sid),
        "staff without permission": await call(api, route, staff_header(STAFF_NO_GRANT), **sid),
        "staff": await call(api, route, staff_header(), **sid),
        "student": await call(api, route, own, **sid),  # last: it may end its own session
    }
    status = {cell: r.status_code for cell, r in cells.items()}
    gate = {cell: not denied(r) for cell, r in cells.items()}
    if kind == "public":
        assert all(gate.values()), status
    elif kind == "staff":
        assert gate["staff"], status
        assert status["staff without permission"] == 403, status
        for cell in ("anonymous", "student", "other student"):
            assert status[cell] == 401, status  # an app token is not an admin token
    else:
        assert status["anonymous"] == 401, status
        assert gate["student"], status
        assert gate["other student"], status
        assert status["staff"] == status["staff without permission"] == 401, status
        if kind == "owned":
            assert status["other student"] == 404, status  # another student's session
