"""AC2: switching to external_hosted validates live links, 422 lists episodes, force overrides."""
from __future__ import annotations

from app.config import EXTERNAL_HOSTED
from app.models import PodcastSettings
from tests.conftest import admin_headers, viewer_headers
from tests.helpers import make_distribution, make_episode, make_settings, switch, switch_to_external


def test_ac2_switch_returns_422_and_lists_episodes_missing_live_link(client, db, ids):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id)
    covered = make_episode(db, org_id=org_id, site_id=site_id, title="有外链的第 01 期")
    missing = make_episode(db, org_id=org_id, site_id=site_id, title="缺外链的第 02 期")
    pending_only = make_episode(
        db, org_id=org_id, site_id=site_id, title="只有待发布外链的第 03 期"
    )
    draft = make_episode(db, org_id=org_id, site_id=site_id, title="草稿期不校验", status="draft")
    make_distribution(db, org_id=org_id, site_id=site_id, episode=covered, platform="platform_a")
    make_distribution(
        db,
        org_id=org_id,
        site_id=site_id,
        episode=pending_only,
        platform="platform_a",
        status="pending",
    )
    db.commit()

    response = switch_to_external(client, site_id=site_id, headers=admin_headers(org_id))

    assert response.status_code == 422
    body = response.json()
    assert body["error_code"] == "HOSTING_SWITCH_BLOCKED"
    details = body["details"]
    assert details["missing_count"] == 2
    listed = {item["id"] for item in details["missing_episodes"]}
    assert str(missing.id) in listed
    assert str(pending_only.id) in listed
    assert str(covered.id) not in listed
    assert str(draft.id) not in listed
    assert all(item["title"] for item in details["missing_episodes"])

    row = db.query(PodcastSettings).filter_by(site_id=site_id).one()
    assert row.hosting_mode == "self_hosted", "被拒绝的切换不得改动站点配置"


def test_ac2_force_true_switches_successfully(client, db, ids):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id)
    missing = make_episode(db, org_id=org_id, site_id=site_id, title="缺外链的第 04 期")
    db.commit()

    rejected = switch_to_external(client, site_id=site_id, headers=admin_headers(org_id))
    assert rejected.status_code == 422

    forced = switch_to_external(
        client,
        site_id=site_id,
        headers=admin_headers(org_id),
        force=True,
        external_feed_url="https://feeds.hosting.example.test/site-02.xml",
    )

    assert forced.status_code == 200
    payload = forced.json()
    assert payload["hosting_mode"] == EXTERNAL_HOSTED
    assert payload["previous_mode"] == "self_hosted"
    assert payload["changed"] is True
    assert payload["forced"] is True
    assert str(missing.id) in {str(item) for item in payload["blocked_episode_ids"]}

    db.expire_all()
    row = db.query(PodcastSettings).filter_by(site_id=site_id).one()
    assert row.hosting_mode == EXTERNAL_HOSTED
    assert row.external_feed_url == "https://feeds.hosting.example.test/site-02.xml"

    detail = client.get(f"/api/public/podcast/episodes/{missing.id}")
    assert detail.status_code == 200
    assert detail.json()["play"] is None
    assert detail.json()["note"] == "暂不可收听"


def test_ac2_all_published_episodes_covered_switches_without_force(client, db, ids):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id)
    for index in range(3):
        episode = make_episode(
            db,
            org_id=org_id,
            site_id=site_id,
            title=f"有外链的第 1{index} 期",
            published_days_ago=index + 1,
        )
        make_distribution(db, org_id=org_id, site_id=site_id, episode=episode, platform="platform_a")
    db.commit()

    response = switch_to_external(client, site_id=site_id, headers=admin_headers(org_id))
    assert response.status_code == 200
    assert response.json()["forced"] is False
    assert response.json()["blocked_episode_ids"] == []


def test_ac2_switch_requires_podcast_admin(client, db, ids):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id)
    db.commit()

    response = switch(
        client,
        site_id=site_id,
        headers=viewer_headers(org_id),
        body={"hosting_mode": EXTERNAL_HOSTED, "force": True},
    )
    assert response.status_code == 403
    assert response.json()["error_code"] == "FORBIDDEN"

    anonymous = client.put(
        "/api/admin/podcast/settings/hosting",
        params={"site_id": str(site_id)},
        json={"hosting_mode": EXTERNAL_HOSTED, "force": True},
    )
    assert anonymous.status_code == 401