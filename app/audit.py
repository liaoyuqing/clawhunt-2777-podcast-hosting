"""Audit trail writer. One row per administrative state change."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog

HOSTING_SWITCH_ACTION = "podcast.hosting_mode.switch"


def write_audit(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    actor_id: str,
    actor_roles: frozenset[str],
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | None,
    before_state: dict[str, Any] | None,
    after_state: dict[str, Any] | None,
    detail: dict[str, Any] | None = None,
) -> AuditLog:
    entry = AuditLog(
        org_id=org_id,
        site_id=site_id,
        actor_id=actor_id,
        actor_role=",".join(sorted(actor_roles)) or None,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        before_state=before_state,
        after_state=after_state,
        detail=detail or {},
        created_by=actor_id,
    )
    session.add(entry)
    session.flush()
    return entry

