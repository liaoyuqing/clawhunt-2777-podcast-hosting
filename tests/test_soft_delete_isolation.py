"""Soft delete and tenant isolation: settings rows are per site and per org."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from app.config import EXTERNAL_HOSTED, SELF_HOSTED
from app.models import PodcastSettings
from app.services.hosting import get_settings_row
from tests.helpers import make_episode, make_settings
from tests.conftest import admin_headers
from tests.helpers import switch


def test_soft_deleted_settings_row_is_ignored(db, ids):
    org_id, site_id = ids["org_id"], ids["site_id"]
    row = make_settings(db, org_id=org_id, site_id=site_id, hosting_mode=EXTERNAL_HOSTED)
    row.deleted_at = datetime.now(timezone.utc)
    db.commit()

    assert get_settings_row(db, site_id) is None

    episode = make_episode(db, org_id=org_id, site_id=site_id, title="软删后第 40 期")
    db.commit()
    from app.cache import MemoryModeCache

    from app.services.hosting import resolve_hosting

    resolved = resolve_hosting(db, MemoryModeCache(), episode)
    assert resolved.effective_mode == SELF_HOSTED


def test_two_sites_keep_independent_modes(client, db, ids):
    org_id = ids["org_id"]
    site_a = ids["site_id"]
    site_b = uuid.uuid4()
    make_settings(db, org_id=org_id, site_id=site_a)
    make_settings(db, org_id=org_id, site_id=site_b)
    episode_b = make_episode(db, org_id=org_id, site_id=site_b, title="B 站第 41 期")
    db.commit()

    switched = switch(
        client,
        site_id=site_a,
        headers=admin_headers(org_id),
        body={"hosting_mode": EXTERNAL_HOSTED, "force": True},
    )
    assert switched.status_code == 200

    db.expire_all()
    row_a = db.query(PodcastSettings).filter_by(site_id=site_a).one()
    row_b = db.query(PodcastSettings).filter_by(site_id=site_b).one()
    assert row_a.hosting_mode == EXTERNAL_HOSTED
    assert row_b.hosting_mode == SELF_HOSTED
    assert client.get(f"/api/public/podcast/episodes/{episode_b.id}/play").status_code == 200