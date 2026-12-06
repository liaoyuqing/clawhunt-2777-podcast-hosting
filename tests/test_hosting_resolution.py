"""Resolution rules, token signing and cache invalidation (unit level)."""
from __future__ import annotations

import time

import pytest

from app.cache import MemoryModeCache
from app.config import EXTERNAL_HOSTED, SELF_HOSTED
from app.errors import ApiError
from app.security import sign_play_token, verify_play_token
from app.services.hosting import ensure_playback_allowed, resolve_hosting
from tests.helpers import make_episode, make_settings, switch
from tests.conftest import admin_headers


def test_missing_settings_row_defaults_to_self_hosted(db, cache, ids):
    episode = make_episode(
        db, org_id=ids["org_id"], site_id=ids["site_id"], title="未配置站点的第 30 期"
    )
    db.commit()

    resolved = resolve_hosting(db, cache, episode)
    assert resolved.site_mode == SELF_HOSTED
    assert resolved.effective_mode == SELF_HOSTED


def test_external_expired_token_is_rejected():
    token, expires_at = sign_play_token(
        "unit-secret", episode_id="e-1", site_id="s-1", ttl_seconds=60, now=1_800_000_000
    )
    assert verify_play_token("unit-secret", token, now=1_800_000_010) is not None
    assert verify_play_token("unit-secret", token, now=expires_at + 1) is None
    assert verify_play_token("other-secret", token, now=1_800_000_010) is None
    assert verify_play_token("unit-secret", "tampered.token", now=1_800_000_010) is None


def test_ensure_playback_allowed_raises_hosting_external(cache, db, ids):
    make_settings(
        db, org_id=ids["org_id"], site_id=ids["site_id"], hosting_mode=EXTERNAL_HOSTED
    )
    episode = make_episode(
        db, org_id=ids["org_id"], site_id=ids["site_id"], title="托管第 31 期"
    )
    db.commit()

    resolved = resolve_hosting(db, cache, episode)
    with pytest.raises(ApiError) as excinfo:
        ensure_playback_allowed(resolved)
    assert excinfo.value.status_code == 409
    assert excinfo.value.error_code == "HOSTING_EXTERNAL"


def test_switch_invalidates_cached_site_mode(client, db, ids, cache):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id)
    episode = make_episode(db, org_id=org_id, site_id=site_id, title="缓存第 32 期")
    db.commit()

    # Warm the cache with the self_hosted value.
    cache.set(str(site_id), SELF_HOSTED, 600)
    assert client.get(f"/api/public/podcast/episodes/{episode.id}/play").status_code == 200

    response = switch(
        client,
        site_id=site_id,
        headers=admin_headers(org_id),
        body={"hosting_mode": EXTERNAL_HOSTED, "force": True},
    )
    assert response.status_code == 200

    assert cache.get(str(site_id)) is None, "切换后必须清掉该站点的模式缓存"
    assert client.get(f"/api/public/podcast/episodes/{episode.id}/play").status_code == 409


def test_memory_cache_expires_entries(monkeypatch):
    cache = MemoryModeCache()
    cache.set("site-x", EXTERNAL_HOSTED, 1)
    assert cache.get("site-x") == EXTERNAL_HOSTED
    now = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: now + 5)
    assert cache.get("site-x") is None


def test_switch_rejects_unknown_mode(client, db, ids):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id)
    db.commit()

    response = switch(
        client,
        site_id=site_id,
        headers=admin_headers(org_id),
        body={"hosting_mode": "hybrid"},
    )
    # Pydantic rejects the literal before the service runs.
    assert response.status_code == 422