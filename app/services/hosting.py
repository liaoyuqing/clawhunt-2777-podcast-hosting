"""Hosting mode resolution and playback gating.

Resolution order:
1. No podcast_settings row for the site -> default self_hosted.
2. An episode level hosting_mode always wins over the site default, in both
   directions (a self hosted site can host one episode externally).
3. Otherwise the site mode applies.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cache import ModeCache
from app.config import DEFAULT_HOSTING_MODE, EXTERNAL_HOSTED, SELF_HOSTED
from app.errors import HOSTING_EXTERNAL, ApiError
from app.models import PodcastDistribution, PodcastEpisode, PodcastSettings


@dataclass(frozen=True)
class ResolvedHosting:
    site_mode: str
    effective_mode: str
    source: str
    settings: PodcastSettings | None

    @property
    def is_external(self) -> bool:
        return self.effective_mode == EXTERNAL_HOSTED


def get_settings_row(session: Session, site_id: uuid.UUID) -> PodcastSettings | None:
    stmt = select(PodcastSettings).where(
        PodcastSettings.site_id == site_id,
        PodcastSettings.deleted_at.is_(None),
    )
    return session.execute(stmt).scalars().first()


def site_mode(session: Session, cache: ModeCache, site_id: uuid.UUID) -> str:
    """Cached site level mode. Every switch invalidates the entry."""
    cached = cache.get(str(site_id))
    if cached in (SELF_HOSTED, EXTERNAL_HOSTED):
        return cached
    row = get_settings_row(session, site_id)
    return row.hosting_mode if row is not None else DEFAULT_HOSTING_MODE


def resolve_hosting(
    session: Session,
    cache: ModeCache,
    episode: PodcastEpisode,
    *,
    use_cache: bool = False,
) -> ResolvedHosting:
    """Resolve the effective hosting mode for one episode.

    The mode cache only stores the site level value, so single episode reads
    read the settings row directly: an episode override is a row level fact
    that a site keyed cache cannot represent, and correctness wins here.
    List endpoints pass use_cache=True because they already filtered on the
    site mode.
    """
    row = get_settings_row(session, episode.site_id)
    if use_cache:
        mode = site_mode(session, cache, episode.site_id)
    else:
        mode = row.hosting_mode if row is not None else DEFAULT_HOSTING_MODE
    if mode != EXTERNAL_HOSTED:
        # A site running self hosted can still mark a single episode as
        # published on a licensed platform; the override wins in both directions.
        if episode.hosting_mode == EXTERNAL_HOSTED:
            return ResolvedHosting(mode, EXTERNAL_HOSTED, "episode", row)
        return ResolvedHosting(mode, SELF_HOSTED, "site", row)
    if episode.hosting_mode == SELF_HOSTED:
        return ResolvedHosting(mode, SELF_HOSTED, "episode", row)
    return ResolvedHosting(mode, EXTERNAL_HOSTED, "site", row)


def ensure_playback_allowed(resolved: ResolvedHosting) -> None:
    """409 HOSTING_EXTERNAL when the effective mode is external hosting."""
    if resolved.is_external:
        raise ApiError(
            409,
            HOSTING_EXTERNAL,
            "本站点由持证托管平台托管，播放链接请从托管平台获取",
        )


def live_distributions(session: Session, episode_id: uuid.UUID) -> list[PodcastDistribution]:
    stmt = select(PodcastDistribution).where(
        PodcastDistribution.episode_id == episode_id,
        PodcastDistribution.status == "live",
        PodcastDistribution.deleted_at.is_(None),
        PodcastDistribution.external_url.is_not(None),
    )
    return list(session.execute(stmt).scalars().all())


def pick_distribution(
    distributions: list[PodcastDistribution], platform_priority: list[str]
) -> PodcastDistribution | None:
    """First live record following the configured platform priority order.

    Platforms absent from the list rank after listed ones, then by creation
    time and id so the result is deterministic across requests.
    """
    if not distributions:
        return None
    rank = {name: index for index, name in enumerate(platform_priority)}
    fallback = len(rank)
    return sorted(
        distributions,
        key=lambda item: (
            rank.get(item.platform, fallback),
            item.created_at.isoformat() if item.created_at else "",
            str(item.id),
        ),
    )[0]


def miniprogram_target(
    distribution: PodcastDistribution, settings: PodcastSettings | None
) -> tuple[str | None, str | None]:
    """Return (app_id, path) only when the value is inside the configured allow-list."""
    if settings is None or distribution.miniprogram_app_id is None:
        return None, None
    if distribution.miniprogram_app_id not in (settings.miniprogram_app_ids or []):
        return None, None
    path = distribution.miniprogram_path
    if path is None or path not in (settings.miniprogram_paths or []):
        return None, path
    return distribution.miniprogram_app_id, path


def episodes_missing_live_link(session: Session, site_id: uuid.UUID) -> list[PodcastEpisode]:
    """Published episodes of the site with zero live external distribution."""
    live_subq = (
        select(PodcastDistribution.episode_id)
        .where(
            PodcastDistribution.status == "live",
            PodcastDistribution.deleted_at.is_(None),
            PodcastDistribution.external_url.is_not(None),
        )
        .scalar_subquery()
    )
    stmt = (
        select(PodcastEpisode)
        .where(
            PodcastEpisode.site_id == site_id,
            PodcastEpisode.status == "published",
            PodcastEpisode.deleted_at.is_(None),
            PodcastEpisode.id.not_in(live_subq),
        )
        .order_by(PodcastEpisode.published_at.asc().nulls_last(), PodcastEpisode.id.asc())
    )
    return list(session.execute(stmt).scalars().all())