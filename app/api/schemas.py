"""Request and response models."""
from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field, field_validator

HostingMode = Literal["self_hosted", "external_hosted"]


class HostingSettingsOut(BaseModel):
    site_id: uuid.UUID
    hosting_mode: HostingMode
    external_feed_url: str | None = None
    platform_priority: list[str] = Field(default_factory=list)
    miniprogram_app_ids: list[str] = Field(default_factory=list)
    miniprogram_paths: list[str] = Field(default_factory=list)


class HostingSwitchIn(BaseModel):
    hosting_mode: HostingMode
    force: bool = False
    external_feed_url: str | None = None
    platform_priority: list[str] | None = None
    miniprogram_app_ids: list[str] | None = None
    miniprogram_paths: list[str] | None = None

    @field_validator("external_feed_url")
    @classmethod
    def _validate_feed_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.lower().startswith(("https://", "http://")):
            raise ValueError("external_feed_url 必须是 http(s) 绝对地址")
        return value

    @field_validator("platform_priority", "miniprogram_app_ids", "miniprogram_paths")
    @classmethod
    def _dedupe_keep_order(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        seen: list[str] = []
        for item in value:
            item = item.strip()
            if item and item not in seen:
                seen.append(item)
        return seen


class HostingSwitchOut(BaseModel):
    site_id: uuid.UUID
    previous_mode: HostingMode
    hosting_mode: HostingMode
    changed: bool
    forced: bool
    blocked_episode_ids: list[uuid.UUID] = Field(default_factory=list)


class PlayLinkOut(BaseModel):
    episode_id: uuid.UUID
    type: Literal["self"] = "self"
    url: str
    token: str
    expires_at: int


class MiniProgramTarget(BaseModel):
    app_id: str
    path: str


class ExternalPlay(BaseModel):
    type: Literal["external"] = "external"
    platform: str
    external_url: str
    miniprogram: MiniProgramTarget | None = None


class SelfPlay(BaseModel):
    type: Literal["self"] = "self"
    url: str
    expires_at: int


class EpisodeDetailOut(BaseModel):
    episode_id: uuid.UUID
    title: str
    status: str
    hosting_mode: str
    hosting_source: str
    play: ExternalPlay | SelfPlay | None = None
    note: str | None = None