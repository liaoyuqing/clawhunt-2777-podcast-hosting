"""AC4: every hosting switch leaves exactly one audit record."""
from __future__ import annotations

from sqlalchemy import select

from app.audit import HOSTING_SWITCH_ACTION
from app.config import EXTERNAL_HOSTED, SELF_HOSTED
from app.models import AuditLog
from tests.conftest import admin_headers
from tests.helpers import make_distribution, make_episode, make_settings, switch


def _audits(db, site_id):
    stmt = (
        select(AuditLog)
        .where(AuditLog.site_id == site_id, AuditLog.action == HOSTING_SWITCH_ACTION)
        .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
    )
    return list(db.execute(stmt).scalars().all())


def test_ac4_each_switch_writes_one_audit_record(client, db, ids):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id)
    episode = make_episode(db, org_id=org_id, site_id=site_id, title="会员访谈 第 10 期")
    make_distribution(db, org_id=org_id, site_id=site_id, episode=episode, platform="platform_a")
    db.commit()

    headers = admin_headers(org_id, actor_id="actor-0901")
    first = switch(client, site_id=site_id, headers=headers, body={"hosting_mode": EXTERNAL_HOSTED})
    assert first.status_code == 200

    second = switch(client, site_id=site_id, headers=headers, body={"hosting_mode": SELF_HOSTED})
    assert second.status_code == 200

    db.expire_all()
    entries = _audits(db, site_id)
    assert len(entries) == 2, "每次切换必须恰好留下一条审计记录"

    outbound, inbound = entries
    assert outbound.actor_id == "actor-0901"
    assert outbound.resource_type == "podcast_settings"
    assert outbound.before_state["hosting_mode"] == SELF_HOSTED
    assert outbound.after_state["hosting_mode"] == EXTERNAL_HOSTED
    assert str(outbound.org_id) == str(org_id)

    assert inbound.before_state["hosting_mode"] == EXTERNAL_HOSTED
    assert inbound.after_state["hosting_mode"] == SELF_HOSTED


def test_ac4_forced_switch_audit_records_force_and_blocked_episodes(client, db, ids):
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id)
    blocked = make_episode(db, org_id=org_id, site_id=site_id, title="缺外链的第 11 期")
    db.commit()

    forced = switch(
        client,
        site_id=site_id,
        headers=admin_headers(org_id),
        body={"hosting_mode": EXTERNAL_HOSTED, "force": True},
    )
    assert forced.status_code == 200

    db.expire_all()
    entries = _audits(db, site_id)
    assert len(entries) == 1
    detail = entries[0].detail
    assert detail["force"] is True
    assert detail["changed"] is True
    assert str(blocked.id) in detail["blocked_episode_ids"]


def test_ac4_rejected_switch_writes_no_audit_record(client, db, ids):
    """A 422 rejection is not a state change, so it must not be audited."""
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id)
    make_episode(db, org_id=org_id, site_id=site_id, title="缺外链的第 12 期")
    db.commit()

    rejected = switch(
        client,
        site_id=site_id,
        headers=admin_headers(org_id),
        body={"hosting_mode": EXTERNAL_HOSTED},
    )
    assert rejected.status_code == 422

    db.expire_all()
    assert _audits(db, site_id) == []


def test_ac4_repeat_switch_same_mode_still_audited(client, db, ids):
    """Re-sending the same mode is accepted and audited with changed=false."""
    org_id, site_id = ids["org_id"], ids["site_id"]
    make_settings(db, org_id=org_id, site_id=site_id, hosting_mode=EXTERNAL_HOSTED)
    db.commit()

    headers = admin_headers(org_id)
    response = switch(
        client, site_id=site_id, headers=headers, body={"hosting_mode": EXTERNAL_HOSTED}
    )
    assert response.status_code == 200
    assert response.json()["changed"] is False

    db.expire_all()
    entries = _audits(db, site_id)
    assert len(entries) == 1
    assert entries[0].detail["changed"] is False