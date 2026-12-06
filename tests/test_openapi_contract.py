"""Contract smoke tests: routes exist with the documented method and status."""
from __future__ import annotations


def test_routes_are_registered(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert "/api/admin/podcast/settings/hosting" in paths
    assert "put" in paths["/api/admin/podcast/settings/hosting"]
    assert "/api/public/podcast/episodes/{episode_id}/play" in paths
    assert "/api/public/podcast/episodes/{episode_id}/audio" in paths
    assert "/api/public/podcast/feed.xml" in paths


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_unknown_episode_is_404(client):
    import uuid

    response = client.get(f"/api/public/podcast/episodes/{uuid.uuid4()}/play")
    assert response.status_code == 404
    assert response.json()["error_code"] == "EPISODE_NOT_FOUND"