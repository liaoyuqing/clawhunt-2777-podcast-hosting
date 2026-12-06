"""Identity adapter.

S2-IAM (身份、角色与数据范围) is not available in this isolated module, so the
actor is resolved from request headers behind this single seam. Replacing
`current_actor` with a real S2-IAM token introspection call is the only change
needed; every endpoint depends on the `Actor` object, never on headers.
"""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, Header

from app.config import PODCAST_ADMIN_ROLE
from app.errors import ApiError


@dataclass(frozen=True)
class Actor:
    actor_id: str
    roles: frozenset[str]
    org_id: str | None = None

    def has_role(self, role: str) -> bool:
        return role in self.roles


def current_actor(
    x_actor_id: str | None = Header(default=None, alias="X-Actor-Id"),
    x_actor_roles: str = Header(default="", alias="X-Actor-Roles"),
    x_org_id: str | None = Header(default=None, alias="X-Org-Id"),
) -> Actor:
    if not x_actor_id:
        raise ApiError(401, "UNAUTHENTICATED", "缺少身份凭证")
    roles = frozenset(part.strip() for part in x_actor_roles.split(",") if part.strip())
    return Actor(actor_id=x_actor_id.strip(), roles=roles, org_id=x_org_id)


def require_role(role: str):
    def _dependency(actor: Actor = Depends(current_actor)) -> Actor:
        if not actor.has_role(role):
            raise ApiError(403, "FORBIDDEN", f"需要 {role} 角色")
        return actor

    return _dependency


def require_podcast_admin(actor: Actor = Depends(require_role(PODCAST_ADMIN_ROLE))) -> Actor:
    return actor

