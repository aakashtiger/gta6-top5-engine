"""Accounts, uploading, scheduling, analytics and the hands-off run."""
import json
import os
import stat
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from clipforge import connections, publish, publishers
from clipforge.discover import Lead
from clipforge.render import RenderOpts
from clipforge.service import Studio, StudioError
from clipforge.social import api
from conftest import make_moment_video

SMALL = RenderOpts(aspect="9:16", scale=0.25, preset="ultrafast")


@pytest.fixture(scope="module")
def clips(media_dir):
    return [str(make_moment_video(media_dir / f"pub{i}.mp4", ev_start=ev)) for i, ev in enumerate((14, 30, 44))]


def rendered(tmp_path, clips, rid="gaming/best-moment", rights="own", n=1, **kw):
    st = Studio(data_dir=tmp_path, tts_cfg={"provider": "tone"}, **kw)
    pid = st.create_project(rid)["project_id"]
    st.add_sources(pid, clips[:n], rights=rights)
    st.analyse(pid)
    st.build(pid)
    st.render(pid, SMALL)
    return st, pid


# ---------------------------------------------------------------- connections
def test_guide_covers_every_platform_and_job():
    for name, g in connections.GUIDE.items():
        for job in connections.JOBS:
            assert g[job]["mode"] in ("none", "key", "manual", "unsupported"), (name, job)
    yt = connections.GUIDE["youtube"]["publish"]
    assert len(yt["steps"]) >= 4 and any("audit" in w for w in yt["warnings"]) and yt["docs"].startswith("https://")
    assert connections.GUIDE["twitch"]["publish"]["mode"] == "unsupported"
    assert connections.GUIDE["tiktok"]["publish"]["mode"] == "manual"
    assert connections.GUIDE["x"]["research"]["mode"] == "key" and "credit" in connections.GUIDE["x"]["research"]["cost"]


def test_store_never_returns_secrets_and_locks_the_file_EC_CONN_02_03(tmp_path):
    s = connections.Store(tmp_path / "secrets" / "c.json")
    st = s.set("youtube", {"client_id": "id-123", "client_secret": "super-secret"})
    assert st["connected"] is False and st["missing"] == ["refresh_token"]
    assert "super-secret" not in json.dumps(s.status()) and "id-123" not in json.dumps(s.status())
    assert stat.S_IMODE(os.stat(s.path).st_mode) == 0o600
    s.set("youtube", {"refresh_token": "rt"})
    assert s.ready("youtube") and s.status_of("youtube")["publish"]["state"] == "connected"
    with pytest.raises(connections.ConnectionError_):
        s.set("youtube", {"password": "x"})
    with pytest.raises(connections.ConnectionError_):
        s.set("myspace", {"x": 1})
    s.disconnect("youtube")
    assert not s.ready("youtube")


def test_corrupt_credentials_file_EC_CONN_01(tmp_path):
    p = tmp_path / "c.json"
    p.write_text("{not json")
    with pytest.raises(connections.ConnectionError_):
        connections.Store(p).status()


def test_routes_and_staleness_EC_CONN_04(tmp_path):
    s = connections.Store(tmp_path / "c.json")
    assert connections.publish_route(s, "youtube") == "setup"
    assert connections.publish_route(s, "x") == "manual" and connections.publish_route(s, "tiktok") == "manual"
    with pytest.raises(connections.ConnectionError_):
        connections.publish_route(s, "twitch")
    y, m, d = map(int, connections.CHECKED.split("-"))
    assert not connections.stale(date(y, m, d) + timedelta(days=30))
    assert connections.stale(date(y, m, d) + timedelta(days=120))


# ---------------------------------------------------------------- a fake platform
class FakePlatform:
    """Answers the calls the vendored clients make, and records them."""

    def __init__(self, stored_privacy="private"):
        self.calls, self.stored_privacy, self.uploaded = [], stored_privacy, 0

    def __call__(self, method, url, headers=None, json_body=None, body=None, expected=(200,), timeout=60, retries=2):
        self.calls.append((method, url.split("?")[0]))
        R = lambda status, payload=None, hdr=None: api.Response(status, hdr or {}, json.dumps(payload or {}).encode())
        if "oauth2.googleapis.com/token" in url:
            return R(200, {"access_token": "at", "expires_in": 3600})
        if "upload/youtube/v3/videos" in url and method == "POST":
            self.meta = json_body
            return R(200, {}, {"location": "https://upload.example/session1"})
        if "upload.example" in url:
            self.uploaded += len(body or b"")
            return R(200, {"id": "YT123"})
        if "youtube/v3/videos" in url:
            return R(200, {"items": [{"status": {"privacyStatus": self.stored_privacy},
                                      "statistics": {"viewCount": "1500", "likeCount": "90", "commentCount": "7"}}]})
        if "youtubeanalytics" in url and "audienceWatchRatio" in url:
            return R(200, {"rows": [[i / 20, 1.0 - 0.03 * i] for i in range(20)]})
        if "youtubeanalytics" in url:
            return R(200, {"columnHeaders": [{"name": "views"}, {"name": "averageViewDuration"},
                                             {"name": "averageViewPercentage"}, {"name": "shares"}],
                           "rows": [[1500, 9.5, 71.0, 12]]})
        if "rupload.facebook.com" in url:
            return R(200, {"success": True})
        if url.endswith("/media") or "/media?" in url:
            return R(200, {"id": "CONTAINER1"})
        if "media_publish" in url:
            return R(200, {"id": "IGMEDIA1"})
        if "CONTAINER1" in url:
            return R(200, {"status_code": "FINISHED"})
        if "IGMEDIA1" in url:
            return R(200, {"permalink": "https://www.instagram.com/reel/abc/"})
        raise AssertionError("unexpected call " + url)


@pytest.fixture
def fake(monkeypatch):
    f = FakePlatform()
    monkeypatch.setattr(api, "request", f)
    return f


YT = {"client_id": "i", "client_secret": "s", "refresh_token": "r"}
IG = {"access_token": "t", "ig_user_id": "1789"}


def test_youtube_upload_and_privacy_readback_EC_PUB_04(fake, clips):
    pub = publishers.YouTubePublisher(YT, "sports")
    spec = publish.PostSpec(clips[0], "He Did Not See The Truck", "desc", ["gta6"], privacy="public", aspect="9:16")
    r = pub.upload(spec)
    assert r["id"] == "YT123" and "/shorts/" in r["url"] and fake.uploaded == Path(clips[0]).stat().st_size
    assert fake.meta["snippet"]["categoryId"] == "17" and fake.meta["status"]["privacyStatus"] == "public"
    assert r["privacy"] == "private" and "audit" in r["warning"]            # asked public, YouTube stored private
    when = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    r2 = pub.upload(publish.PostSpec(clips[0], "T", "", publish_at=when))
    assert fake.meta["status"]["privacyStatus"] == "private" and "publishAt" in fake.meta["status"] and "warning" not in r2
    assert pub.validate(publish.PostSpec(clips[0], "t" * 101, "")) and pub.validate(publish.PostSpec(clips[0], " ", ""))


def test_youtube_metrics_with_retention(fake):
    m = publishers.YouTubePublisher(YT).metrics("YT123")
    assert m["views"] == 1500 and m["avg_view_seconds"] == 9.5 and len(m["retention"]) == 20 and m["shares"] == 12


def test_instagram_reel_flow(fake, clips):
    pub = publishers.InstagramPublisher(IG)
    assert pub.validate(publish.PostSpec(clips[0], "t", "d", aspect="16:9"))             # EC-PUB-02
    r = pub.upload(publish.PostSpec(clips[0], "Title", "A caption", ["a", "b"], aspect="9:16"))
    assert r["id"] == "IGMEDIA1" and r["url"].startswith("https://www.instagram.com/")
    order = [u for _, u in fake.calls]
    assert any("rupload" in u for u in order) and any("media_publish" in u for u in order)
    assert pub.caption(publish.PostSpec("x", "T", "Body", ["one", "#two"])) == "Body\n\n#one #two"


def test_manual_kit_has_everything_needed(tmp_path, clips):
    kit = publishers.ManualKit("x", tmp_path).upload(publish.PostSpec(clips[0], "A title", "x" * 500, ["gta6"]))
    d = Path(kit["kit"])
    assert kit["manual"] and (d / "video.mp4").exists() and (d / "HOW_TO_POST.txt").read_text().startswith("1.")
    assert len((d / "caption.txt").read_text()) <= 280                                       # X limit applied


def test_queue_is_idempotent_and_time_based_EC_PUB_07_09(tmp_path, clips):
    q = publishers.Queue(tmp_path / "q.json")
    due = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    spec = publish.PostSpec(clips[0], "T", "D", publish_at=due)
    q.add("instagram", spec, "p1", 0)
    q.add("instagram", spec, "p1", 0)
    assert len(q.rows()) == 1 and q.due() == []
    assert len(q.due(datetime.now(timezone.utc) + timedelta(hours=3))) == 1


# ---------------------------------------------------------------- service publishing
def test_publish_routes_per_platform(tmp_path, clips, fake):
    st, pid = rendered(tmp_path, clips)
    out = st.publish(pid, ["youtube", "x", "twitch"], schedule=False)
    by = {r["platform"]: r for r in out["results"]}
    assert "not connected" in by["youtube"]["error"] and "Connections" in by["youtube"]["error"]
    assert by["x"]["manual"] and Path(by["x"]["kit"]).exists()
    assert "not a publishing destination" in by["twitch"]["error"]
    st.connect("youtube", YT)
    out = st.publish(pid, ["youtube"], schedule=False)
    assert out["results"][0]["id"] == "YT123"
    again = st.publish(pid, ["youtube"], schedule=False)
    assert again["results"][0]["skipped"] == "already published"                            # EC-PUB-07
    assert st.project(pid).published[-1]["id"] == "YT123"


def test_instagram_is_queued_then_posted_when_due_EC_PUB_09_10(tmp_path, clips, fake):
    st, pid = rendered(tmp_path, clips)
    st.connect("instagram", IG)
    out = st.publish(pid, ["instagram"], schedule=True)
    assert out["results"][0]["queued"] and st.publish_due() == []                           # not due yet
    done = st.publish_due(datetime.now(timezone.utc) + timedelta(days=3))
    assert done[0]["id"] == "IGMEDIA1"
    assert st.publish_due(datetime.now(timezone.utc) + timedelta(days=3)) == []             # posted once
    assert any(r.get("id") == "IGMEDIA1" for r in st.project(pid).published)


def test_stale_render_and_rights_still_block(tmp_path, clips):
    st, pid = rendered(tmp_path, clips, rights="unknown")
    assert "rights unknown" in st.publish(pid, ["x"])["blocked"][0][0]
    st2, pid2 = rendered(tmp_path / "b", clips)
    st2.edit(pid2, 0, "hook", {"text": "changed"})
    with pytest.raises(StudioError):
        st2.publish(pid2, ["x"])


def test_performance_is_fetched_and_feeds_learning_EC_PERF_01(tmp_path, clips, fake):
    st, pid = rendered(tmp_path, clips)
    st.connect("youtube", YT)
    st.publish(pid, ["youtube", "x"], schedule=False)
    res = st.fetch_performance(pid)
    assert res["updated"] == 1                                                              # the manual X post has no metrics
    rec = st.performance()[0]
    assert rec["views"] == 1500 and len(rec["retention"]) == 20 and rec["features"]["items"]
    assert rec["features"]["narration"] in ("auto", "hook", "light", "full", "none")
    st.fetch_performance(pid)
    assert len(st.performance()) == 1                                                       # latest reading replaces, never duplicates


# ---------------------------------------------------------------- checks, estimates, jobs
def test_doctor_names_fixes(tmp_path):
    d = Studio(data_dir=tmp_path).doctor()
    names = {c["name"]: c for c in d["checks"]}
    assert names["ffmpeg"]["ok"] and d["ready"]
    assert all("fix" in c or c["ok"] or "note" in c for c in d["checks"])


def test_estimate_shows_cost_before_running(tmp_path, clips):
    st = Studio(data_dir=tmp_path)
    pid = st.create_project("gaming/top5-moments")["project_id"]
    st.add_sources(pid, clips, rights="own")
    full = st.estimate(pid)
    cut = st.estimate(pid, budget_per_source=1)
    assert full["watch_sheets"] == full["watch_sheets_for_full_coverage"] == 9 and full["coverage"] == 1.0
    assert cut["watch_sheets"] == 3 and cut["coverage"] < 0.5 and full["judge_calls"] == 15


def test_background_job_reports_progress_and_blocks_doubles_EC_JOB_01_02(tmp_path):
    st = Studio(data_dir=tmp_path)
    pid = st.create_project("gaming/best-moment")["project_id"]

    def slow(progress=None):
        progress("Halfway", 0.5)
        time.sleep(0.4)
        return {"ok": True}
    jid = st.start_job("render", pid, slow)["job_id"]
    with pytest.raises(StudioError):
        st.start_job("render", pid, slow)
    time.sleep(0.15)
    assert st.job(jid)["message"] == "Halfway" and st.job(jid)["state"] == "running"
    time.sleep(0.6)
    assert st.job(jid)["state"] == "done" and st.job(jid)["result"] == {"ok": True}

    def boom():
        raise RuntimeError("disk full")
    j2 = st.start_job("render", pid, boom)["job_id"]
    time.sleep(0.2)
    assert st.job(j2)["state"] == "failed" and "disk full" in st.job(j2)["error"]
    assert st.failures.rows()


def test_hands_off_run_from_research_to_kit(tmp_path, clips):
    st = Studio(data_dir=tmp_path, tts_cfg={"provider": "tone"},
                searchers={"youtube.search": lambda q: [Lead(c, "youtube", f"moment {i}", views=5000, age_hours=5, duration=60)
                                                        for i, c in enumerate(clips)]})
    pid = st.create_project("gaming/best-moment", auto_publish=True)["project_id"]
    for s in ():
        pass
    seen = []
    out = st.automate(pid, ["x"], progress=lambda m, f: seen.append((m, f)))
    assert out["research"]["found"] == 3 and out["renders"] and not out["renders"][0]["failed"]
    assert seen[0][0] == "Looking for sources" and seen[-1] == ("Done", 1.0)
    # research found third-party footage and this format has only an opening line: publishing is held back, with the reason
    assert out["publish"]["blocked"]


def test_hands_off_run_stops_with_a_reason_when_nothing_is_found(tmp_path):
    st = Studio(data_dir=tmp_path, searchers={"youtube.search": lambda q: []})
    pid = st.create_project("gaming/best-moment")["project_id"]
    out = st.automate(pid)
    assert "no sources" in out["stopped"]
