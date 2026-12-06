"""AC3: an episode level self_hosted override still issues play links on an external site."""
from __future__ import annotations

from app.config import EXTERNAL_HOSTED, SELF_HOSTED, get_settings
from app.security import verify_play_token
from app.services.hosting import resolve_hosting
from tests.conftest import admin_headers
from tests.helpers import make_distribution, make_episode, make_settings, switch_to_external


def test_ac3_episode_override_keeps_play_link_issuable(client, db, ids):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id)
    overridden = make_episode(
        db,
        org_id=org_id,
        site_id=site_id,
        title="本地自托管特辑",
        hosting_mode=SELF_HOSTED,
    )
    plain = make_episode(db, org_id=org_id, site_id=site_id, title="跟随站点托管")
    make_distribution(
        db, org_id=org_id, site_id=site_id, episode=overridden, platform="platform_a"
    )
    make_distribution(db, org_id=org_id, site_id=site_id, episode=plain, platform="platform_a")
    db.commit()

    switched = switch_to_external(client, site_id=site_id, headers=admin_headers(org_id))
    assert switched.status_code == 200
    assert switched.json()["hosting_mode"] == EXTERNAL_HOSTED

    override_play = client.get(f"/api/public/podcast/episodes/{overridden.id}/play")
    assert override_play.status_code == 200
    payload = override_play.json()
    assert payload["type"] == "self"
    token_payload = verify_play_token(get_settings().play_signing_key, payload["token"])
    assert token_payload is not None
    assert token_payload["e"] == str(overridden.id)
    assert token_payload["s"] == str(site_id)

    site_play = client.get(f"/api/public/podcast/episodes/{plain.id}/play")
    assert site_play.status_code == 409
    assert site_play.json()["error_code"] == "HOSTING_EXTERNAL"


def test_ac3_detail_reports_override_source(client, db, ids, cache):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id, hosting_mode=EXTERNAL_HOSTED)
    overridden = make_episode(
        db, org_id=org_id, site_id=site_id, title="本地自托管特辑", hosting_mode=SELF_HOSTED
    )
    db.commit()

    resolved = resolve_hosting(db, cache, overridden)
    assert resolved.site_mode == EXTERNAL_HOSTED
    assert resolved.effective_mode == SELF_HOSTED
    assert resolved.source == "episode"

    detail = client.get(f"/api/public/podcast/episodes/{overridden.id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["hosting_mode"] == SELF_HOSTED
    assert body["hosting_source"] == "episode"
    assert body["play"]["type"] == "self"


def test_ac3_override_does_not_leak_to_other_episodes(client, db, ids):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id, hosting_mode=EXTERNAL_HOSTED)
    overridden = make_episode(
        db, org_id=org_id, site_id=site_id, title="本地自托管特辑", hosting_mode=SELF_HOSTED
    )
    other = make_episode(db, org_id=org_id, site_id=site_id, title="跟随站点托管")
    db.commit()

    assert client.get(f"/api/public/podcast/episodes/{overridden.id}/play").status_code == 200
    assert client.get(f"/api/public/podcast/episodes/{other.id}/play").status_code == 409

def test_override_works_in_the_other_direction_too(client, db, ids):
    """A self_hosted site can publish one episode on a licensed platform."""
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id, hosting_mode=SELF_HOSTED)
    external_episode = make_episode(
        db,
        org_id=org_id,
        site_id=site_id,
        title="平台独播特辑",
        hosting_mode=EXTERNAL_HOSTED,
    )
    local_episode = make_episode(db, org_id=org_id, site_id=site_id, title="本地节目")
    make_distribution(
        db,
        org_id=org_id,
        site_id=site_id,
        episode=external_episode,
        platform="platform_a",
        external_url="https://platform-a.example.test/ep-30",
    )
    db.commit()

    blocked = client.get(f"/api/public/podcast/episodes/{external_episode.id}/play")
    assert blocked.status_code == 409
    assert blocked.json()["error_code"] == "HOSTING_EXTERNAL"

    detail = client.get(f"/api/public/podcast/episodes/{external_episode.id}").json()
    assert detail["hosting_mode"] == EXTERNAL_HOSTED
    assert detail["hosting_source"] == "episode"
    assert detail["play"]["type"] == "external"

    assert client.get(f"/api/public/podcast/episodes/{local_episode.id}/play").status_code == 200
