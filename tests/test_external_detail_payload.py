"""Episode detail payload in external mode: platform, external_url, allow-listed miniprogram target."""
from __future__ import annotations

from app.config import EXTERNAL_HOSTED, SELF_HOSTED
from tests.helpers import make_distribution, make_episode, make_settings


def test_detail_uses_platform_priority_order(client, db, ids):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(
        db,
        org_id=org_id,
        site_id=site_id,
        hosting_mode=EXTERNAL_HOSTED,
        platform_priority=["platform_b", "platform_a"],
    )
    episode = make_episode(db, org_id=org_id, site_id=site_id, title="会员访谈 第 20 期")
    first = make_distribution(
        db,
        org_id=org_id,
        site_id=site_id,
        episode=episode,
        platform="platform_a",
        external_url="https://platform-a.example.test/ep-20",
    )
    second = make_distribution(
        db,
        org_id=org_id,
        site_id=site_id,
        episode=episode,
        platform="platform_b",
        external_url="https://platform-b.example.test/ep-20",
    )
    db.commit()

    body = client.get(f"/api/public/podcast/episodes/{episode.id}").json()
    play = body["play"]
    assert play["type"] == "external"
    assert play["platform"] == "platform_b"
    assert play["external_url"] == second.external_url
    assert play["external_url"] != first.external_url


def test_detail_ignores_non_live_distributions(client, db, ids):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(
        db,
        org_id=org_id,
        site_id=site_id,
        hosting_mode=EXTERNAL_HOSTED,
        platform_priority=["platform_a"],
    )
    episode = make_episode(db, org_id=org_id, site_id=site_id, title="会员访谈 第 21 期")
    make_distribution(
        db, org_id=org_id, site_id=site_id, episode=episode, platform="platform_a", status="removed"
    )
    live = make_distribution(
        db, org_id=org_id, site_id=site_id, episode=episode, platform="platform_c", status="live"
    )
    db.commit()

    play = client.get(f"/api/public/podcast/episodes/{episode.id}").json()["play"]
    assert play["platform"] == "platform_c"
    assert play["external_url"] == live.external_url


def test_detail_miniprogram_target_only_from_allow_list(client, db, ids):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(
        db,
        org_id=org_id,
        site_id=site_id,
        hosting_mode=EXTERNAL_HOSTED,
        platform_priority=["platform_a"],
        miniprogram_app_ids=["wx0000000000000001"],
        miniprogram_paths=["pages/episode/index"],
    )
    allowed = make_episode(db, org_id=org_id, site_id=site_id, title="白名单内第 22 期")
    make_distribution(
        db,
        org_id=org_id,
        site_id=site_id,
        episode=allowed,
        platform="platform_a",
        miniprogram_app_id="wx0000000000000001",
        miniprogram_path="pages/episode/index",
    )
    disallowed = make_episode(db, org_id=org_id, site_id=site_id, title="白名单外第 23 期")
    make_distribution(
        db,
        org_id=org_id,
        site_id=site_id,
        episode=disallowed,
        platform="platform_a",
        miniprogram_app_id="wx9999999999999999",
        miniprogram_path="pages/episode/index",
    )
    db.commit()

    inside = client.get(f"/api/public/podcast/episodes/{allowed.id}").json()["play"]
    assert inside["miniprogram"] == {
        "app_id": "wx0000000000000001",
        "path": "pages/episode/index",
    }

    outside = client.get(f"/api/public/podcast/episodes/{disallowed.id}").json()["play"]
    assert outside["miniprogram"] is None
    assert outside["platform"] == "platform_a"


def test_detail_self_hosted_payload_is_unchanged(client, db, ids):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id, hosting_mode=SELF_HOSTED)
    episode = make_episode(db, org_id=org_id, site_id=site_id, title="本地第 24 期")
    db.commit()

    body = client.get(f"/api/public/podcast/episodes/{episode.id}").json()
    assert body["hosting_mode"] == SELF_HOSTED
    assert body["hosting_source"] == "site"
    assert body["play"]["type"] == "self"
    assert body["play"]["expires_at"] > 0