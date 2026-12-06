"""AC1: external_hosted -> play link 409 HOSTING_EXTERNAL, stable audio 404."""
from __future__ import annotations

from app.config import EXTERNAL_HOSTED
from app.models import PodcastSettings
from tests.helpers import make_audio_asset, make_distribution, make_episode, make_settings


def test_ac1_play_link_returns_409_hosting_external(client, db, ids):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id, hosting_mode=EXTERNAL_HOSTED)
    episode = make_episode(db, org_id=org_id, site_id=site_id, title="会员访谈 第 01 期")
    make_audio_asset(db, org_id=org_id, site_id=site_id, episode=episode)
    make_distribution(db, org_id=org_id, site_id=site_id, episode=episode, platform="platform_a")
    db.commit()

    response = client.get(f"/api/public/podcast/episodes/{episode.id}/play")

    assert response.status_code == 409
    body = response.json()
    assert body["error_code"] == "HOSTING_EXTERNAL"
    assert body["message"]


def test_ac1_stable_audio_link_returns_404(client, db, ids):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id, hosting_mode=EXTERNAL_HOSTED)
    episode = make_episode(db, org_id=org_id, site_id=site_id, title="会员访谈 第 02 期")
    asset = make_audio_asset(db, org_id=org_id, site_id=site_id, episode=episode)
    db.commit()

    response = client.get(f"/api/public/podcast/episodes/{episode.id}/audio")

    assert response.status_code == 404
    assert response.json()["error_code"] == "EXTERNAL_AUDIO_HIDDEN"
    # The audio object stays archived, not deleted: the row still exists.
    db.expire_all()
    db.refresh(asset)
    assert asset.archived is True
    assert asset.object_key == episode.audio_object_key


def test_ac1_self_hosted_site_still_issues_play_link(client, db, ids):
    """Negative control: the same endpoints keep working in self_hosted mode."""
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id)
    episode = make_episode(db, org_id=org_id, site_id=site_id, title="会员访谈 第 03 期")
    db.commit()

    response = client.get(f"/api/public/podcast/episodes/{episode.id}/play")
    assert response.status_code == 200
    payload = response.json()
    assert payload["type"] == "self"
    assert payload["token"]

    audio = client.get(
        f"/api/public/podcast/episodes/{episode.id}/audio", follow_redirects=False
    )
    assert audio.status_code == 302


def test_ac1_feed_redirects_to_hosted_platform_and_404_without_config(client, db, ids):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(
        db,
        org_id=org_id,
        site_id=site_id,
        hosting_mode=EXTERNAL_HOSTED,
        external_feed_url="https://feeds.hosting.example.test/site-01.xml",
    )
    db.commit()

    response = client.get(
        "/api/public/podcast/feed.xml",
        params={"site_id": str(site_id)},
        follow_redirects=False,
    )
    assert response.status_code == 301
    assert response.headers["location"] == "https://feeds.hosting.example.test/site-01.xml"

    row = db.query(PodcastSettings).filter_by(site_id=site_id).one()
    row.external_feed_url = None
    db.commit()

    missing = client.get(
        "/api/public/podcast/feed.xml",
        params={"site_id": str(site_id)},
        follow_redirects=False,
    )
    assert missing.status_code == 404
    assert missing.json()["error_code"] == "FEED_NOT_CONFIGURED"