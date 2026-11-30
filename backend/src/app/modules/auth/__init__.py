"""AUTH (identity): identity, sessions, roles, profiles and consent. Public API of the module."""

from __future__ import annotations

from typing import Any

from app.modules.auth.contracts.dto import BoardProfile, EnrolmentDTO, StaffGrantDTO
from app.modules.auth.internal.services.boards import (
    get_board_opt_outs,
    get_board_profiles,
    get_enrolments,
)
from app.modules.auth.internal.services.enrolments import get_active_enrolments, get_enrolment
from app.modules.auth.internal.services.staff_lookup import list_users_with_permission

CODE = "AUTH"
SCHEMA = "identity"

__all__ = [
    "CODE",
    "SCHEMA",
    "BoardProfile",
    "EnrolmentDTO",
    "StaffGrantDTO",
    "get_active_enrolments",
    "get_board_opt_outs",
    "get_board_profiles",
    "get_enrolment",
    "get_enrolments",
    "job_handlers",
    "list_users_with_permission",
    "periodic_jobs",
    "routers",
    "startup",
]


def routers() -> list[Any]:
    from app.modules.auth.internal.routes.admin_roles import router as admin_roles_router
    from app.modules.auth.internal.routes.auth import router as auth_router
    from app.modules.auth.internal.routes.auth_social import router as social_router
    from app.modules.auth.internal.routes.enrolments import router as enrolments_router
    from app.modules.auth.internal.routes.me import router as me_router
    from app.modules.auth.internal.routes.me_security import router as me_security_router
    from app.modules.auth.internal.routes.meta_webhooks import router as meta_router
    from app.modules.auth.internal.routes.profile import router as profile_router
    from app.modules.auth.internal.routes.reference import documents_router
    from app.modules.auth.internal.routes.reference import router as reference_router
    from app.modules.auth.internal.routes.staff_sso import router as staff_sso_router

    return [
        auth_router,
        social_router,
        me_router,
        me_security_router,
        meta_router,
        staff_sso_router,
        profile_router,
        enrolments_router,
        reference_router,
        documents_router,
        admin_roles_router,
    ]


def startup() -> None:
    """Register the DB-backed grants loader used by ``can``/``require`` (R-03), the session
    revoker COM uses when it bans a user, and PLAN's recipient and enrolment loaders."""
    from app.core.db import sessionmaker
    from app.core.security.actor import set_grants_loader
    from app.modules import com, plan
    from app.modules.auth.internal.services.rbac import make_grants_loader
    from app.modules.auth.internal.services.recipients import load_enrolments, load_recipients
    from app.modules.auth.internal.services.sessions import BanRevoker

    set_grants_loader(make_grants_loader(lambda: sessionmaker()()))
    com.set_session_revoker(BanRevoker())
    plan.set_recipient_loader(load_recipients)
    plan.set_enrolment_loader(load_enrolments)


def job_handlers() -> dict[str, Any]:
    from app.modules.auth.internal.jobs import cleanup

    return {cleanup.KIND: cleanup.handle}


def periodic_jobs() -> list[Any]:
    from app.modules.auth.internal.jobs import cleanup

    return [cleanup.PERIODIC]
