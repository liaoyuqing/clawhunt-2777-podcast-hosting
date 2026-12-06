"""Admin endpoints: read settings, switch hosting mode."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends

from app.api.deps import Cache, DbSession
from app.api.schemas import HostingSettingsOut, HostingSwitchIn, HostingSwitchOut
from app.config import SELF_HOSTED
from app.iam import Actor, require_podcast_admin
from app.models import PodcastSettings
from app.services.hosting import get_settings_row
from app.services.switching import switch_hosting_mode

router = APIRouter(prefix="/api/admin/podcast", tags=["podcast-admin"])


@router.get("/settings", response_model=HostingSettingsOut)
def read_settings(
    site_id: uuid.UUID,
    session: DbSession,
    actor: Actor = Depends(require_podcast_admin),
) -> HostingSettingsOut:
    row = get_settings_row(session, site_id)
    if row is None:
        return HostingSettingsOut(site_id=site_id, hosting_mode=SELF_HOSTED)
    return HostingSettingsOut(
        site_id=row.site_id,
        hosting_mode=row.hosting_mode,
        external_feed_url=row.external_feed_url,
        platform_priority=list(row.platform_priority or []),
        miniprogram_app_ids=list(row.miniprogram_app_ids or []),
        miniprogram_paths=list(row.miniprogram_paths or []),
    )


@router.put("/settings/hosting", response_model=HostingSwitchOut)
def switch_hosting(
    payload: HostingSwitchIn,
    site_id: uuid.UUID,
    session: DbSession,
    cache: Cache,
    actor: Actor = Depends(require_podcast_admin),
) -> HostingSwitchOut:
    """Switch the site hosting mode. podcast_admin only; always audited."""
    org_id = _require_org(actor)
    outcome = switch_hosting_mode(
        session,
        cache,
        actor=actor,
        org_id=org_id,
        site_id=site_id,
        target_mode=payload.hosting_mode,
        force=payload.force,
        external_feed_url=payload.external_feed_url,
        platform_priority=payload.platform_priority,
        miniprogram_app_ids=payload.miniprogram_app_ids,
        miniprogram_paths=payload.miniprogram_paths,
    )
    session.commit()
    return HostingSwitchOut(
        site_id=site_id,
        previous_mode=outcome.previous_mode,
        hosting_mode=outcome.current_mode,
        changed=outcome.changed,
        forced=outcome.forced,
        blocked_episode_ids=[episode.id for episode in outcome.blocked_episodes],
    )


def _require_org(actor: Actor) -> uuid.UUID:
    if not actor.org_id:
        from app.errors import ApiError

        raise ApiError(400, "ORG_REQUIRED", "缺少组织上下文")
    try:
        return uuid.UUID(actor.org_id)
    except ValueError as exc:
        from app.errors import ApiError

        raise ApiError(400, "ORG_INVALID", "组织标识格式不正确") from exc
