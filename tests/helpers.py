"""Fixture factories: all data is fictional."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import EXTERNAL_HOSTED, SELF_HOSTED
from app.models import (
    PodcastAudioAsset,
    PodcastDistribution,
    PodcastEpisode,
    PodcastSettings,
)


def make_settings(
    db: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    hosting_mode: str = SELF_HOSTED,
    external_feed_url: str | None = None,
    platform_priority: list[str] | None = None,
    miniprogram_app_ids: list[str] | None = None,
    miniprogram_paths: list[str] | None = None,
) -> PodcastSettings:
    row = PodcastSettings(
        org_id=org_id,
        site_id=site_id,
        hosting_mode=hosting_mode,
        external_feed_url=external_feed_url,
        platform_priority=platform_priority or [],
        miniprogram_app_ids=miniprogram_app_ids or [],
        miniprogram_paths=miniprogram_paths or [],
        created_by="fixture",
    )
    db.add(row)
    db.flush()
    return row


def make_episode(
    db: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    title: str,
    status: str = "published",
    hosting_mode: str | None = None,
    published_days_ago: int = 1,
) -> PodcastEpisode:
    episode = PodcastEpisode(
        org_id=org_id,
        site_id=site_id,
        title=title,
        status=status,
        hosting_mode=hosting_mode,
        audio_object_key=f"audio/{uuid.uuid4().hex}.mp3",
        duration_seconds=1800,
        published_at=datetime.now(timezone.utc) - timedelta(days=published_days_ago),
        created_by="fixture",
    )
    db.add(episode)
    db.flush()
    return episode


def make_distribution(
    db: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    episode: PodcastEpisode,
    platform: str,
    status: str = "live",
    external_url: str | None = None,
    miniprogram_app_id: str | None = None,
    miniprogram_path: str | None = None,
) -> PodcastDistribution:
    row = PodcastDistribution(
        org_id=org_id,
        site_id=site_id,
        episode_id=episode.id,
        platform=platform,
        status=status,
        external_url=external_url or f"https://{platform}.example.test/ep/{uuid.uuid4().hex}",
        miniprogram_app_id=miniprogram_app_id,
        miniprogram_path=miniprogram_path,
        created_by="fixture",
    )
    db.add(row)
    db.flush()
    return row


def make_audio_asset(
    db: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    episode: PodcastEpisode,
) -> PodcastAudioAsset:
    row = PodcastAudioAsset(
        org_id=org_id,
        site_id=site_id,
        episode_id=episode.id,
        object_key=episode.audio_object_key or "audio/missing.mp3",
        size_bytes=1024,
        archived=True,
        created_by="fixture",
    )
    db.add(row)
    db.flush()
    return row


def switch(client, *, site_id: uuid.UUID, headers: dict[str, str], body: dict):
    return client.put(
        "/api/admin/podcast/settings/hosting",
        params={"site_id": str(site_id)},
        json=body,
        headers=headers,
    )


def switch_to_external(client, *, site_id, headers, **extra):
    body = {"hosting_mode": EXTERNAL_HOSTED}
    body.update(extra)
    return switch(client, site_id=site_id, headers=headers, body=body)
