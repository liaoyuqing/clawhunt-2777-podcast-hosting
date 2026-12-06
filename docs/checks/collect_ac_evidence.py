"""Collect machine readable evidence for the four acceptance criteria.

Runs against the PostgreSQL 16 instance named by DATABASE_URL, creating a
throwaway schema, applying the alembic migration and driving the real HTTP
layer through FastAPI TestClient. Output is a fixed field log written to
docs/checks/ac-states.log: AC, 状态项, 期望值, 实测值, 证据文件.

Usage (from the repository root, with DATABASE_URL exported):
    python docs/checks/collect_ac_evidence.py
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from app.cache import MemoryModeCache, get_mode_cache  # noqa: E402
from app.config import EXTERNAL_HOSTED, SELF_HOSTED, reset_settings_cache  # noqa: E402
from app.db import get_session  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import AuditLog, PodcastSettings  # noqa: E402
from tests.helpers import (  # noqa: E402
    make_audio_asset,
    make_distribution,
    make_episode,
    make_settings,
    switch,
    switch_to_external,
)

SCHEMA = f"podcast_evidence_{uuid.uuid4().hex[:8]}"
LINES: list[str] = []


def record(ac: str, item: str, expected: str, actual: str, evidence: str) -> None:
    LINES.append(f"{ac}\t{item}\t{expected}\t{actual}\t{evidence}")


def headers(org_id: uuid.UUID, actor: str = "actor-0701") -> dict[str, str]:
    return {
        "X-Actor-Id": actor,
        "X-Actor-Roles": "podcast_admin",
        "X-Org-Id": str(org_id),
    }


def main() -> int:
    if not os.environ.get("DATABASE_URL"):
        print("DATABASE_URL is required")
        return 2
    os.environ.setdefault("PODCAST_PLAY_SIGNING_KEY", "evidence-signing-key")
    os.environ.setdefault("PODCAST_AUDIO_CDN_BASE", "https://media.example.test")
    os.environ["PODCAST_DB_SCHEMA"] = SCHEMA
    reset_settings_cache()

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    command.upgrade(cfg, "head")

    from app.db import get_session_factory

    session = get_session_factory()()
    cache = MemoryModeCache()
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_mode_cache] = lambda: cache
    client = TestClient(app)

    org_id = uuid.uuid4()
    site_id = uuid.uuid4()

    # ---------- AC1 ----------
    make_settings(session, org_id=org_id, site_id=site_id, hosting_mode=EXTERNAL_HOSTED)
    ep1 = make_episode(session, org_id=org_id, site_id=site_id, title="证据用第 01 期")
    make_audio_asset(session, org_id=org_id, site_id=site_id, episode=ep1)
    make_distribution(session, org_id=org_id, site_id=site_id, episode=ep1, platform="platform_a")
    session.commit()

    play = client.get(f"/api/public/podcast/episodes/{ep1.id}/play")
    record(
        "AC1",
        "GET /api/public/podcast/episodes/{id}/play (external)",
        "409 HOSTING_EXTERNAL",
        f"{play.status_code} {play.json().get('error_code')}",
        "api/public.py:issue_play_link",
    )
    audio = client.get(f"/api/public/podcast/episodes/{ep1.id}/audio")
    record(
        "AC1",
        "GET /api/public/podcast/episodes/{id}/audio (external)",
        "404",
        f"{audio.status_code} {audio.json().get('error_code')}",
        "api/public.py:stable_audio_link",
    )
    feed = client.get(
        "/api/public/podcast/feed.xml", params={"site_id": str(site_id)}, follow_redirects=False
    )
    record(
        "AC1",
        "GET /api/public/podcast/feed.xml (no platform feed configured)",
        "404",
        f"{feed.status_code} {feed.json().get('error_code')}",
        "api/public.py:site_feed",
    )

    feed_configured = uuid.uuid4()
    make_settings(
        session,
        org_id=org_id,
        site_id=feed_configured,
        hosting_mode=EXTERNAL_HOSTED,
        external_feed_url="https://feeds.hosting.example.test/site-09.xml",
    )
    session.commit()
    redirect = client.get(
        "/api/public/podcast/feed.xml",
        params={"site_id": str(feed_configured)},
        follow_redirects=False,
    )
    record(
        "AC1",
        "GET /api/public/podcast/feed.xml (platform feed configured)",
        "301 -> configured feed",
        f"{redirect.status_code} {redirect.headers.get('location')}",
        "api/public.py:site_feed",
    )

    # ---------- AC2 ----------
    site2 = uuid.uuid4()
    make_settings(session, org_id=org_id, site_id=site2)
    covered = make_episode(session, org_id=org_id, site_id=site2, title="有外链第 02 期")
    missing = make_episode(session, org_id=org_id, site_id=site2, title="缺外链第 03 期")
    make_distribution(session, org_id=org_id, site_id=site2, episode=covered, platform="platform_a")
    session.commit()

    rejected = switch_to_external(client, site_id=site2, headers=headers(org_id))
    body = rejected.json()
    record(
        "AC2",
        "PUT /api/admin/podcast/settings/hosting (published episode without live link)",
        "422 + episode list",
        f"{rejected.status_code} {body.get('error_code')} missing_count="
        f"{body.get('details', {}).get('missing_count')}",
        "services/switching.py:switch_hosting_mode",
    )
    record(
        "AC2",
        "422 payload lists the blocked episode id",
        str(missing.id),
        ",".join(body.get("details", {}).get("missing_episode_ids", [])),
        "services/switching.py:switch_hosting_mode",
    )

    forced = switch_to_external(client, site_id=site2, headers=headers(org_id), force=True)
    record(
        "AC2",
        "PUT .../hosting with force=true",
        "200 changed forced=true",
        f"{forced.status_code} changed={forced.json().get('changed')} "
        f"forced={forced.json().get('forced')}",
        "services/switching.py:switch_hosting_mode",
    )

    # ---------- AC3 ----------
    site3 = uuid.uuid4()
    make_settings(session, org_id=org_id, site_id=site3)
    overridden = make_episode(
        session,
        org_id=org_id,
        site_id=site3,
        title="本地自托管特辑",
        hosting_mode=SELF_HOSTED,
    )
    plain = make_episode(session, org_id=org_id, site_id=site3, title="跟随站点托管")
    make_distribution(session, org_id=org_id, site_id=site3, episode=overridden, platform="platform_a")
    make_distribution(session, org_id=org_id, site_id=site3, episode=plain, platform="platform_a")
    session.commit()

    switched = switch_to_external(client, site_id=site3, headers=headers(org_id))
    record(
        "AC3",
        "site switched to external_hosted",
        "200",
        str(switched.status_code),
        "services/switching.py:switch_hosting_mode",
    )
    override_play = client.get(f"/api/public/podcast/episodes/{overridden.id}/play")
    record(
        "AC3",
        "play link for episode with self_hosted override",
        "200 type=self",
        f"{override_play.status_code} type={override_play.json().get('type')}",
        "services/hosting.py:resolve_hosting",
    )
    site_play = client.get(f"/api/public/podcast/episodes/{plain.id}/play")
    record(
        "AC3",
        "play link for episode without override (same site)",
        "409 HOSTING_EXTERNAL",
        f"{site_play.status_code} {site_play.json().get('error_code')}",
        "services/hosting.py:resolve_hosting",
    )

    # ---------- AC4 ----------
    site4 = uuid.uuid4()
    make_settings(session, org_id=org_id, site_id=site4)
    session.commit()
    switch(
        client, site_id=site4, headers=headers(org_id), body={"hosting_mode": EXTERNAL_HOSTED}
    )
    switch(
        client, site_id=site4, headers=headers(org_id), body={"hosting_mode": SELF_HOSTED}
    )
    session.expire_all()
    rows = (
        session.query(AuditLog)
        .filter(AuditLog.site_id == site4, AuditLog.action == "podcast.hosting_mode.switch")
        .all()
    )
    record(
        "AC4",
        "audit rows after two accepted switches",
        "2",
        str(len(rows)),
        "audit.py:write_audit",
    )
    record(
        "AC4",
        "audit row states",
        "self_hosted->external_hosted then back",
        " | ".join(
            f"{row.before_state.get('hosting_mode')}->{row.after_state.get('hosting_mode')}"
            for row in rows
        ),
        "models.py:AuditLog",
    )

    settings_row = session.query(PodcastSettings).filter_by(site_id=site4).one()
    record(
        "AC4",
        "final site mode",
        SELF_HOSTED,
        settings_row.hosting_mode,
        "models.py:PodcastSettings",
    )

    client.close()
    session.close()
    from app.db import get_engine

    get_engine().dispose()
    admin = create_engine(os.environ["DATABASE_URL"], future=True)
    with admin.begin() as connection:
        connection.execute(text(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE'))
    admin.dispose()

    header = "AC\t状态项\t期望值\t实测值\t证据文件"
    log = "\n".join([header, *LINES]) + "\n"
    out = ROOT / "docs" / "checks" / "ac-states.log"
    out.write_text(log, encoding="utf-8")
    print(log)
    print(f"written: {out}")
    print(f"collected_at={datetime.now(timezone.utc).isoformat(timespec='seconds')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())