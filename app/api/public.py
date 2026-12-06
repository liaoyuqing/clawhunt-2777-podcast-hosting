"""Public podcast endpoints: playback link, stable audio link, detail, feed."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Response
from fastapi.responses import RedirectResponse

from app.api.deps import AppSettings, Cache, DbSession
from app.api.schemas import EpisodeDetailOut, ExternalPlay, MiniProgramTarget, PlayLinkOut, SelfPlay
from app.config import EXTERNAL_HOSTED
from app.errors import ApiError
from app.models import PodcastEpisode
from app.security import sign_play_token
from app.services.hosting import (
    ensure_playback_allowed,
    get_settings_row,
    live_distributions,
    miniprogram_target,
    pick_distribution,
    resolve_hosting,
)

router = APIRouter(prefix="/api/public/podcast", tags=["podcast-public"])

EPISODE_NOT_FOUND = "EPISODE_NOT_FOUND"
EXTERNAL_AUDIO_HIDDEN = "EXTERNAL_AUDIO_HIDDEN"


def _load_episode(session: DbSession, episode_id: uuid.UUID) -> PodcastEpisode:
    episode = session.get(PodcastEpisode, episode_id)
    if episode is None or episode.deleted_at is not None:
        raise ApiError(404, EPISODE_NOT_FOUND, "节目不存在")
    return episode


@router.get("/episodes/{episode_id}/play", response_model=PlayLinkOut)
def issue_play_link(
    episode_id: uuid.UUID,
    session: DbSession,
    cache: Cache,
    settings: AppSettings,
) -> PlayLinkOut:
    """Signed, short lived playback link.

    Returns 409 HOSTING_EXTERNAL whenever the effective mode for this episode
    is external hosting (an episode level self_hosted override still issues).
    """
    episode = _load_episode(session, episode_id)
    resolved = resolve_hosting(session, cache, episode)
    ensure_playback_allowed(resolved)

    token, expires_at = sign_play_token(
        settings.play_signing_key,
        episode_id=str(episode.id),
        site_id=str(episode.site_id),
        ttl_seconds=settings.play_link_ttl_seconds,
    )
    base = settings.audio_cdn_base or ""
    url = f"{base}/audio/{episode.audio_object_key or episode.id}?t={token}"
    return PlayLinkOut(
        episode_id=episode.id, url=url, token=token, expires_at=expires_at
    )


@router.get("/episodes/{episode_id}/audio")
def stable_audio_link(
    episode_id: uuid.UUID,
    session: DbSession,
    cache: Cache,
    settings: AppSettings,
) -> Response:
    """Stable audio URL. 404 in external mode: the file is archived, not served."""
    episode = _load_episode(session, episode_id)
    resolved = resolve_hosting(session, cache, episode)
    if resolved.is_external:
        raise ApiError(
            404,
            EXTERNAL_AUDIO_HIDDEN,
            "托管模式下本站不对外提供音频文件",
        )
    token, _expires_at = sign_play_token(
        settings.play_signing_key,
        episode_id=str(episode.id),
        site_id=str(episode.site_id),
        ttl_seconds=settings.play_link_ttl_seconds,
    )
    base = settings.audio_cdn_base or ""
    target = f"{base}/audio/{episode.audio_object_key or episode.id}?t={token}"
    return RedirectResponse(url=target, status_code=302)


@router.get("/episodes/{episode_id}", response_model=EpisodeDetailOut)
def episode_detail(
    episode_id: uuid.UUID,
    session: DbSession,
    cache: Cache,
    settings: AppSettings,
) -> EpisodeDetailOut:
    """Episode detail. In external mode `play` carries the hosting platform link."""
    episode = _load_episode(session, episode_id)
    resolved = resolve_hosting(session, cache, episode)

    if not resolved.is_external:
        token, expires_at = sign_play_token(
            settings.play_signing_key,
            episode_id=str(episode.id),
            site_id=str(episode.site_id),
            ttl_seconds=settings.play_link_ttl_seconds,
        )
        base = settings.audio_cdn_base or ""
        play = SelfPlay(
            url=f"{base}/audio/{episode.audio_object_key or episode.id}?t={token}",
            expires_at=expires_at,
        )
        return EpisodeDetailOut(
            episode_id=episode.id,
            title=episode.title,
            status=episode.status,
            hosting_mode=resolved.effective_mode,
            hosting_source=resolved.source,
            play=play,
        )

    settings_row = get_settings_row(session, episode.site_id)
    priority = list(settings_row.platform_priority or []) if settings_row else []
    chosen = pick_distribution(live_distributions(session, episode.id), priority)
    if chosen is None:
        return EpisodeDetailOut(
            episode_id=episode.id,
            title=episode.title,
            status=episode.status,
            hosting_mode=resolved.effective_mode,
            hosting_source=resolved.source,
            play=None,
            note="暂不可收听",
        )

    app_id, path = miniprogram_target(chosen, settings_row)
    mini = MiniProgramTarget(app_id=app_id, path=path) if app_id and path else None
    return EpisodeDetailOut(
        episode_id=episode.id,
        title=episode.title,
        status=episode.status,
        hosting_mode=resolved.effective_mode,
        hosting_source=resolved.source,
        play=ExternalPlay(
            platform=chosen.platform,
            external_url=chosen.external_url or "",
            miniprogram=mini,
        ),
    )


@router.get("/feed.xml")
def site_feed(session: DbSession, cache: Cache, site_id: uuid.UUID) -> Response:
    """301 to the hosted platform feed; 404 when the site has no feed configured."""
    row = get_settings_row(session, site_id)
    mode = row.hosting_mode if row is not None else "self_hosted"
    if mode != EXTERNAL_HOSTED:
        raise ApiError(404, "FEED_SELF_HOSTED", "自托管模式下本站 Feed 由本地发布管线提供，本端点不代理")
    if not row or not row.external_feed_url:
        raise ApiError(404, "FEED_NOT_CONFIGURED", "尚未配置托管平台 Feed 地址")
    return RedirectResponse(url=row.external_feed_url, status_code=301)