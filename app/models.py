"""SQLAlchemy models for the podcast hosting module."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class OrgSiteMixin:
    """Every business table carries org_id and site_id for tenant isolation."""

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AuditColumnsMixin:
    """Shared audit/soft-delete columns required by the platform convention.

    Python side defaults are set as well as server defaults so freshly flushed
    objects already carry timestamps (ordering code never sees NULL).
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False
    )
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utcnow,
        onupdate=_utcnow,
        server_default=func.now(),
        nullable=False,
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PodcastSettings(OrgSiteMixin, AuditColumnsMixin, Base):
    """Site level podcast configuration; one live row per site_id."""

    __tablename__ = "podcast_settings"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    hosting_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'self_hosted'")
    )
    external_feed_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    platform_priority: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    miniprogram_app_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    miniprogram_paths: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )

    __table_args__ = (
        CheckConstraint(
            "hosting_mode IN ('self_hosted', 'external_hosted')",
            name="ck_podcast_settings_hosting_mode",
        ),
        Index(
            "uq_podcast_settings_site",
            "site_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )


class PodcastEpisode(OrgSiteMixin, AuditColumnsMixin, Base):
    """A podcast episode. hosting_mode overrides the site default when set."""

    __tablename__ = "podcast_episodes"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'draft'")
    )
    hosting_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    audio_object_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'published', 'archived')",
            name="ck_podcast_episodes_status",
        ),
        CheckConstraint(
            "hosting_mode IS NULL OR hosting_mode IN ('self_hosted', 'external_hosted')",
            name="ck_podcast_episodes_hosting_mode",
        ),
        Index("ix_podcast_episodes_site_status", "site_id", "status"),
    )


class PodcastDistribution(OrgSiteMixin, AuditColumnsMixin, Base):
    """External distribution record: where an episode is published on a hosting platform."""

    __tablename__ = "podcast_distributions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    episode_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("podcast_episodes.id"), nullable=False
    )
    platform: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'pending'")
    )
    external_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    miniprogram_app_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    miniprogram_path: Mapped[str | None] = mapped_column(String(255), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('live', 'pending', 'removed')",
            name="ck_podcast_distributions_status",
        ),
        Index("ix_podcast_distributions_episode_status", "episode_id", "status"),
        Index("ix_podcast_distributions_site_platform", "site_id", "platform"),
    )


class PodcastAudioAsset(OrgSiteMixin, AuditColumnsMixin, Base):
    """Original audio object. Kept archived even when the site runs externally."""

    __tablename__ = "podcast_audio_assets"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    episode_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("podcast_episodes.id"), nullable=False
    )
    object_key: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default=text("'audio/mpeg'")
    )
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    archived: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )

    __table_args__ = (Index("ix_podcast_audio_assets_episode", "episode_id"),)


class AuditLog(OrgSiteMixin, AuditColumnsMixin, Base):
    """Append-only audit trail for administrative actions."""

    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_role: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    before_state: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    after_state: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    detail: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    __table_args__ = (Index("ix_audit_logs_site_created", "site_id", "created_at"),)
