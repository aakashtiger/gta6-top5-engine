"""Web API: the review UI's contract."""
import pytest
from starlette.testclient import TestClient

from clipforge.service import Studio
from clipforge.web import build_app
from conftest import make_moment_video


@pytest.fixture
def client(tmp_path):
    return TestClient(build_app(Studio(data_dir=tmp_path, tts_cfg={"provider": "tone"})))


@pytest.fixture(scope="module")
def vids(media_dir):
    return [str(make_moment_video(media_dir / f"web{i}.mp4", ev_start=ev)) for i, ev in enumerate((10, 26, 42))]


def test_page_and_formats(client):
    assert "ClipForge" in client.get("/").text
    assert "gaming" in client.get("/api/formats").json()


def test_review_flow_over_http(client, vids):
    pid = client.post("/api/projects", json={"format_id": "gaming/top5-moments"}).json()["project_id"]
    r = client.post(f"/api/projects/{pid}/sources", json={"urls": vids, "rights": "own"}).json()
    assert len(r["added"]) == 3
    assert client.post(f"/api/projects/{pid}/analyse", json={}).status_code == 200
    v = client.post(f"/api/projects/{pid}/build", json={}).json()["videos"][0]
    item = v["items"][0]
    assert item["candidate_id"] and "score" in item
    img = client.get(f"/api/projects/{pid}/thumb/{item['candidate_id']}")
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
    e = client.post(f"/api/projects/{pid}/timeline/0/edit",
                    json={"op": "narration", "args": {"item_id": item["item_id"], "text": "Watch this."}})
    assert e.json()["items"][0]["narration"] == "Watch this."
    assert client.get(f"/api/projects/{pid}/timeline/0/alternatives").status_code == 200
    assert client.get(f"/api/projects/{pid}").json()["stage"] == "timeline"


def test_errors_are_clean_400s_EC_UI_02(client):
    r = client.post("/api/projects", json={"format_id": "nope/nope"})
    assert r.status_code == 400 and "unknown format" in r.json()["error"]
    assert client.get("/api/projects/proj_missing").status_code == 400
    pid = client.post("/api/projects", json={"format_id": "gaming/best-moment"}).json()["project_id"]
    assert client.post(f"/api/projects/{pid}/sources", json={"urls": []}).status_code == 400


def test_media_route_blocks_traversal_EC_UI_01(client):
    pid = client.post("/api/projects", json={"format_id": "gaming/best-moment"}).json()["project_id"]
    assert client.get(f"/media/{pid}/project.json").status_code == 200
    assert client.get(f"/media/{pid}/../../../etc/passwd").status_code == 404
    assert client.get(f"/media/{pid}/%2e%2e/%2e%2e/etc/passwd").status_code == 404
