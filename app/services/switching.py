"""Hosting mode switch use case: validation, audit trail, cache invalidation."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.audit import HOSTING_SWITCH_ACTION, write_audit
from app.cache import ModeCache
from app.config import EXTERNAL_HOSTED, SELF_HOSTED, VALID_HOSTING_MODES
from app.errors import ApiError
from app.iam import Actor
from app.models import PodcastEpisode, PodcastSettings
from app.services.hosting import episodes_missing_live_link, get_settings_row

SWITCH_LOCK_NAMESPACE = "podcast_settings_hosting"


@dataclass
class SwitchOutcome:
    """Result of one switch request."""

    settings: PodcastSettings
    previous_mode: str
    current_mode: str
    changed: bool
    forced: bool
    blocked_episodes: list[PodcastEpisode] = field(default_factory=list)

    def to_audit_state(self) -> dict[str, Any]:
        return {
            "hosting_mode": self.current_mode,
            "external_feed_url": self.settings.external_feed_url,
            "platform_priority": list(self.settings.platform_priority or []),
            "miniprogram_app_ids": list(self.settings.miniprogram_app_ids or []),
            "miniprogram_paths": list(self.settings.miniprogram_paths or []),
        }


def _lock_site(session: Session, site_id: uuid.UUID) -> None:
    """Serialize concurrent switches for one site inside the transaction."""
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": f"{SWITCH_LOCK_NAMESPACE}:{site_id}"},
        )


def _override_count(session: Session, site_id: uuid.UUID) -> int:
    stmt = select(PodcastEpisode.id).where(
        PodcastEpisode.site_id == site_id,
        PodcastEpisode.hosting_mode == SELF_HOSTED,
        PodcastEpisode.deleted_at.is_(None),
    )
    return len(list(session.execute(stmt).scalars().all()))


def switch_hosting_mode(
    session: Session,
    cache: ModeCache,
    *,
    actor: Actor,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    target_mode: str,
    force: bool,
    external_feed_url: str | None = None,
    platform_priority: list[str] | None = None,
    miniprogram_app_ids: list[str] | None = None,
    miniprogram_paths: list[str] | None = None,
) -> SwitchOutcome:
    if target_mode not in VALID_HOSTING_MODES:
        raise ApiError(
            422,
            "INVALID_HOSTING_MODE",
            "hosting_mode 只能是 self_hosted 或 external_hosted",
            {"allowed": list(VALID_HOSTING_MODES), "received": target_mode},
        )

    _lock_site(session, site_id)
    row = get_settings_row(session, site_id)
    if row is None:
        row = PodcastSettings(
            org_id=org_id,
            site_id=site_id,
            hosting_mode=SELF_HOSTED,
            platform_priority=[],
            miniprogram_app_ids=[],
            miniprogram_paths=[],
            created_by=actor.actor_id,
        )
        session.add(row)
        session.flush()

    previous_mode = row.hosting_mode
    before_state = {
        "hosting_mode": previous_mode,
        "external_feed_url": row.external_feed_url,
        "platform_priority": list(row.platform_priority or []),
        "miniprogram_app_ids": list(row.miniprogram_app_ids or []),
        "miniprogram_paths": list(row.miniprogram_paths or []),
    }

    blocked: list[PodcastEpisode] = []
    forced = False
    switching_out = target_mode == EXTERNAL_HOSTED and previous_mode == SELF_HOSTED
    if switching_out:
        blocked = episodes_missing_live_link(session, site_id)
        if blocked and not force:
            raise ApiError(
                422,
                "HOSTING_SWITCH_BLOCKED",
                "存在缺少 live 外链的已发布节目，无法切换到托管模式",
                {
                    "missing_count": len(blocked),
                    "missing_episode_ids": [str(episode.id) for episode in blocked],
                    "missing_episodes": [
                        {
                            "id": str(episode.id),
                            "title": episode.title,
                            "published_at": (
                                episode.published_at.isoformat()
                                if episode.published_at is not None
                                else None
                            ),
                        }
                        for episode in blocked
                    ],
                    "hint": "补齐分发后重试，或传 force=true 强制切换",
                },
            )
        forced = bool(blocked and force)

    row.hosting_mode = target_mode
    if external_feed_url is not None:
        row.external_feed_url = external_feed_url
    if platform_priority is not None:
        row.platform_priority = platform_priority
    if miniprogram_app_ids is not None:
        row.miniprogram_app_ids = miniprogram_app_ids
    if miniprogram_paths is not None:
        row.miniprogram_paths = miniprogram_paths

    changed = previous_mode != target_mode
    outcome = SwitchOutcome(
        settings=row,
        previous_mode=previous_mode,
        current_mode=target_mode,
        changed=changed,
        forced=forced,
        blocked_episodes=blocked,
    )

    # Every accepted switch request leaves exactly one audit row, including a
    # no-op switch (same mode), where detail.changed is false.
    write_audit(
        session,
        org_id=org_id,
        site_id=site_id,
        actor_id=actor.actor_id,
        actor_roles=actor.roles,
        action=HOSTING_SWITCH_ACTION,
        resource_type="podcast_settings",
        resource_id=row.id,
        before_state=before_state,
        after_state=outcome.to_audit_state(),
        detail={
            "changed": changed,
            "force": forced,
            "blocked_episode_ids": [str(episode.id) for episode in blocked],
            "self_hosted_override_episodes": _override_count(session, site_id),
        },
    )

    session.flush()
    cache.invalidate(str(site_id))
    return outcome