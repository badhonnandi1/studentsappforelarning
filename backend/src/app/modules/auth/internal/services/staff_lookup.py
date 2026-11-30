"""``list_users_with_permission``: who holds a permission, and in which scopes (06 §C.3, CMS).

Only active users count. Super admins are left out: they hold every permission through the
bypass in ``can``, and an automatic queue should not route ordinary work to them.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.contracts.dto import StaffGrantDTO
from app.modules.auth.internal.models import RoleGrant, RolePermission, User

SUPER_ADMIN = "super_admin"


async def list_users_with_permission(session: AsyncSession, permission: str) -> list[StaffGrantDTO]:
    stmt = (
        select(RoleGrant.user_id, RoleGrant.role_code, RoleGrant.scope_type, RoleGrant.scope_id)
        .join(RolePermission, RolePermission.role_code == RoleGrant.role_code)
        .join(User, User.id == RoleGrant.user_id)
        .where(
            RolePermission.permission_code == permission,
            RoleGrant.revoked_at.is_(None),
            RoleGrant.role_code != SUPER_ADMIN,
            User.status == "active",
        )
        .distinct()
        .order_by(RoleGrant.user_id)
    )
    return [
        StaffGrantDTO(user_id=u, role_code=r, scope_type=t, scope_id=s)
        for u, r, t, s in (await session.execute(stmt)).all()
    ]
