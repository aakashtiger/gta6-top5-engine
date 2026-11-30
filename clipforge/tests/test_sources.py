"""Where footage comes from, per category, and what we learn about it before clipping."""
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from clipforge import discover, evidence, ingest, media, ocr, platforms
from clipforge.discover import Lead
from clipforge.models import Platform, Source, SourceKind
from clipforge.pipeline import Project
from clipforge.service import Studio
from conftest import make_moment_video, speech_words

FONT = Path(__file__).resolve().parent.parent / "clipforge" / "assets" / "fonts" / "archivo-black.ttf"


# ---------------------------------------------------------------- platform fit per category
def test_research_looks_where_the_category_lives(catalog):
    def plats(rid, status=None):
        return {r["platform"] for r in platforms.research_plan(catalog[rid], set()) if status in (None, r["status"])}
    assert "twitch" in plats("gaming/top5-moments") and "twitch" in plats("irl/funny-moments")
    assert "twitch" not in plats("podcast/viral-clips") and "twitch" not in plats("lifestyle/kitchen-finds")
    assert "instagram" in plats("lifestyle/kitchen-finds", "links_only")
    assert "x" in plats("gaming/top5-moments", "needs_setup")
    live = platforms.research_plan(catalog["irl/live-autoclip"], set())
    assert {r["platform"] for r in live if r["status"] == "no_matching_kind"} >= {"reddit"}   # no live streams there


def test_connected_platform_becomes_ready(catalog):
    plan = platforms.research_plan(catalog["gaming/top5-moments"], {"twitch"})
    assert any(r["platform"] == "twitch" and r["method"] == "top_clips" and r["status"] == "ready" for r in plan)


def test_unknown_platform_in_recipe_EC_PLAT_01(catalog):
    r = {**catalog["gaming/best-moment"], "sources": {"platforms": ["myspace"]}}
    assert platforms.research_plan(r, set())[0]["status"] == "unknown_platform"


def test_matrix_is_complete():
    m = {r["platform"]: r for r in platforms.matrix()}
    assert set(m) >= {"youtube", "twitch", "kick", "reddit", "x", "instagram", "facebook", "tiktok"}
    assert "gaming" in m["twitch"]["best_for"] and "lifestyle" in m["instagram"]["best_for"]


# ---------------------------------------------------------------- stage 0 screening
def test_screening_EC_RES_04_06_07(catalog):
    top5 = catalog["gaming/top5-moments"]                  # fresh footage format: 48 h
    assert "too_old" in discover.screen(Lead("u", "youtube", "crash", age_hours=300), top5)
    assert discover.screen(Lead("u", "youtube", "crash", age_hours=10, duration=600), top5) is None
    assert "too_short" in discover.screen(Lead("u", "youtube", "x", age_hours=1, duration=2), top5)
    assert discover.screen(Lead("u", "youtube", "GTA 6 funny moments compilation", age_hours=1), top5) == "compilation"
    assert discover.screen(Lead("u", "youtube", "old but fine", age_hours=9000, duration=3000),
                           catalog["podcast/viral-clips"]) is None                          # evergreen format
    live = catalog["irl/live-autoclip"]
    assert "wrong_kind" in discover.screen(Lead("u", "youtube", "vod", kind="vod", duration=900), live)


def test_research_reports_what_each_method_did_EC_RES_05_08(catalog):
    def yt(q):
        return [Lead("https://y/fresh", "youtube", "wild chase", views=9000, age_hours=5, duration=700),
                Lead("https://y/old", "youtube", "old clip", views=10**6, age_hours=900, duration=700)]

    def reddit(sub, q):
        raise ConnectionError("429 rate limited")
    out = discover.run(catalog["gaming/top5-moments"], {"game": "GTA 6"}, {}, 10,
                       {"youtube.search": yt, "reddit.subreddit_top": reddit})
    cov = {(c["platform"], c["method"]): c for c in out["coverage"]}
    assert cov[("youtube", "search")]["status"] == "checked" and cov[("youtube", "search")]["looked_at"]
    assert cov[("reddit", "subreddit_top")]["status"] == "blocked" and "429" in cov[("reddit", "subreddit_top")]["error"]
    assert cov[("twitch", "top_clips")]["status"] == "needs_setup"
    assert cov[("kick", None)]["status"] == "links_only"
    assert [l.url for l in out["leads"]] == ["https://y/fresh"]
    assert any(s["why"].startswith("too_old") for s in out["screened_out"])


def test_channel_link_expands_EC_SRC_05(monkeypatch):
    class FakeYDL:
        def __init__(self, opts): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def extract_info(self, url, download=False):
            return {"extractor_key": "YoutubeTab", "channel": "Some Channel", "entries": [
                {"_type": "playlist", "entries": [
                    {"url": "https://youtu.be/a", "title": "A", "duration": 900, "view_count": 5},
                    {"url": "https://youtu.be/b", "title": "B", "duration": 40, "view_count": 9}]}]}
    import yt_dlp
    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    leads = discover.expand_channel("https://www.youtube.com/@some")
    assert [l.url for l in leads] == ["https://youtu.be/a", "https://youtu.be/b"]
    assert leads[0].creator == "Some Channel" and leads[1].kind == "short" and leads[0].kind == "vod"


def test_service_channel_link_adds_latest_and_lists_rest(tmp_path, monkeypatch, moment_video):
    st = Studio(data_dir=tmp_path)
    pid = st.create_project("podcast/viral-clips")["project_id"]

    def fake_info(url, cookies=None):
        if "@chan" in url:
            raise ingest.IngestError("playlist/channel URL: expand with discover.expand_channel first")
        return Source(url=url, platform=Platform.YOUTUBE, title=url[-2:], duration=60.0)
    monkeypatch.setattr(ingest, "fetch_info", fake_info)
    monkeypatch.setattr(discover, "expand_channel", lambda url, n=15: [
        Lead(f"https://youtu.be/v{i}", "youtube", f"ep {i}", duration=1800) for i in range(5)])
    monkeypatch.setattr(ingest, "download", lambda src, d, **k: setattr(src, "local_path", str(moment_video)))
    monkeypatch.setattr(ingest, "fetch_chat", lambda src, d: [])
    monkeypatch.setattr(ingest, "enrich", lambda src, d, c=None: {"transcript": "platform_captions", "chapters": 2, "comment_marks": 7})
    out = st.add_sources(pid, ["https://www.youtube.com/@chan"], rights="own", channel_take=2)
    assert len(out["added"]) == 2 and len(out["more_from_channels"]) == 3
    assert out["added"][0]["evidence"]["transcript"] == "platform_captions"
    again = st.add_sources(pid, ["https://youtu.be/v0"], rights="own")                      # EC-SRC-12
    assert again["added"] == [] and again["failed"] == []


def test_live_link_is_not_downloaded(tmp_path, monkeypatch):
    st = Studio(data_dir=tmp_path)
    pid = st.create_project("irl/live-autoclip")["project_id"]
    monkeypatch.setattr(ingest, "fetch_info", lambda url, c=None: Source(url=url, platform=Platform.TWITCH,
                                                                         kind=SourceKind.LIVE, title="live now"))
    monkeypatch.setattr(ingest, "download", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not download a live stream")))
    out = st.add_sources(pid, ["https://www.twitch.tv/someone"], rights="own")
    assert out["added"][0]["kind"] == "live"


# ---------------------------------------------------------------- enrichment
def test_missing_transcript_is_recorded_not_hidden_EC_ENRICH_01_02(tmp_path, moment_video, monkeypatch):
    src = Source(url=str(moment_video), platform=Platform.LOCAL, local_path=str(moment_video), duration=60.0)

    def no_whisper(path, **k):
        raise ImportError("faster_whisper")
    monkeypatch.setattr(ingest, "transcribe", no_whisper)
    rep = ingest.enrich(src, tmp_path)
    assert rep["transcript"].startswith("absent") and "faster-whisper" in rep["transcript"]
    assert src.meta["evidence"]["transcript"] == rep["transcript"]


def test_chapters_from_platform_metadata():
    ch = ingest.chapters_from_info({"chapters": [{"start_time": 0, "end_time": 60, "title": "Intro"},
                                                 {"start_time": 60, "end_time": 300, "title": "The build"}]})
    assert ch == [(0.0, 60.0, "Intro"), (60.0, 300.0, "The build")]
    arr, bounds = evidence.topic_unit([], 300, ch)
    assert 60.0 in bounds


# ---------------------------------------------------------------- on-screen text
def test_ocr_bisects_to_the_moment_a_number_changed_EC_OCR_01():
    calls = []

    def reader(t):
        calls.append(t)
        return [(t, "IND 145/3" if t < 71.3 else "IND 145/4", 0.1, 0.08), (t, "LIVE", 0.9, 0.08)]
    items = ocr.scan("x", 120.0, max_frames=6, reader=reader)          # coarse pass: every 20 s
    assert len(calls) <= 12                                             # 6 coarse + a few to bisect
    ch = evidence.ocr_channels(items, 120)
    first = min(t for t, txt, _, _ in items if txt.endswith("/4"))
    assert 70 <= first <= 73.5                                          # placed within about 2 s
    assert ch["ocr_event"][66:71].max() == 1


@pytest.mark.skipif(not ocr.available(), reason="OCR engine not installed")
def test_ocr_reads_a_real_scoreboard(media_dir):
    p = media_dir / "score.mp4"
    txt = (f"drawtext=fontfile='{FONT}':text='IND 145/3':x=20:y=14:fontsize=40:fontcolor=white:enable='lt(t,9)',"
           f"drawtext=fontfile='{FONT}':text='IND 145/4':x=20:y=14:fontsize=40:fontcolor=white:enable='gte(t,9)'")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x1E5631:s=640x360:d=16:r=10",
                    "-vf", txt, "-c:v", "libx264", "-preset", "ultrafast", str(p)], check=True)
    items = ocr.scan(str(p), 16.0, max_frames=4)
    texts = {t for _, t, _, _ in items}
    assert any("145/3" in t.replace(" ", "") for t in texts) and any("145/4" in t.replace(" ", "") for t in texts)
    ch = evidence.ocr_channels(items, 16)
    assert ch["ocr_event"].max() == 1


# ---------------------------------------------------------------- full quality (SOP 4.4)
def test_render_uses_full_quality_section_EC_HQ_01(tmp_path, catalog, media_dir):
    low = make_moment_video(media_dir / "low.mp4", w=320, h=180)
    high = make_moment_video(media_dir / "high.mp4", w=1280, h=720)
    st = Studio(data_dir=tmp_path)
    pid = st.create_project("gaming/best-moment")["project_id"]
    p = st.project(pid)
    src = p.add_source(Source(url="https://youtu.be/abc", platform=Platform.YOUTUBE, local_path=str(low),
                              duration=60.0, rights=__import__("clipforge.models", fromlist=["RightsBasis"]).RightsBasis.OWN))
    p.analyse(src)
    p.build_timelines()

    def fetcher(s, a, b, out_dir, **k):                    # stands in for the 1080p section download
        t0 = max(0.0, a - 2)
        out = Path(out_dir) / f"hq_{int(t0)}.mp4"
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(t0), "-t", str(b + 2 - t0), "-i", str(high),
                        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(out)], check=True)
        return {"path": str(out), "t0": t0, "start": t0, "end": b + 2}
    assert st.fetch_full_quality(pid, fetcher)["fetched"] >= 1
    from clipforge.render import RenderOpts
    rep = p.render(RenderOpts(aspect="9:16", scale=0.25, preset="ultrafast"))[0]
    item = [r for r in rep["items"] if r["item"] != "cold_open"][0]
    assert item["quality"] == "full" and item["source_height"] == 720

    def broken(*a, **k):
        raise ingest.IngestError("section failed")
    p.sources[src.id].meta["hq"] = []
    res = st.fetch_full_quality(pid, broken)
    assert res["failed"]                                    # reported, render still works from the analysis copy
    rep = p.render(RenderOpts(aspect="9:16", scale=0.25, preset="ultrafast"))[0]
    assert [r for r in rep["items"] if r["item"] != "cold_open"][0]["quality"] == "analysis_copy"


# ---------------------------------------------------------------- reposts
def test_same_clip_from_two_channels_appears_once_EC_SEL_07_09(tmp_path, catalog, media_dir):
    a = make_moment_video(media_dir / "viral_a.mp4", ev_start=20)
    b = media_dir / "viral_b.mp4"                                       # the repost: re-encoded, smaller, quieter
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(a), "-vf", "scale=256:144", "-af", "volume=0.6",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-c:a", "aac", "-b:a", "64k", str(b)], check=True)
    others = [make_moment_video(media_dir / f"other{i}.mp4", ev_start=ev) for i, ev in enumerate((40, 12, 30))]
    p = Project(catalog["gaming/top5-moments"], tmp_path)
    # the repost is listed first and was uploaded later; the original must still win
    p.analyse(p.add_source(Source(url=str(b), local_path=str(b), creator="reposter", published_at="2026-11-20T00:00:00Z")))
    p.analyse(p.add_source(Source(url=str(a), local_path=str(a), creator="original", published_at="2026-11-18T00:00:00Z")))
    for i, o in enumerate(others):
        p.analyse(p.add_source(Source(url=str(o), local_path=str(o), creator=f"other{i}")))
    tl = p.build_timelines()[0]
    who = [p.sources[it.source_id].creator for it in tl.items]
    assert "original" in who and "reposter" not in who, who
    assert len(who) == len(set(who)) and len(tl.items) >= 3            # the gap was filled, never padded
    assert any(f.startswith("repost_of:") for c in p.candidates.values() for f in c.flags)


def test_same_picture_different_sound_is_not_a_repost_EC_SEL_08(media_dir):
    a = make_moment_video(media_dir / "set_a.mp4", ev_start=20)
    b = media_dir / "set_b.mp4"                                         # same framing, different audio (another episode)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(a), "-f", "lavfi", "-i", "sine=f=1700:d=60",
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-shortest", str(b)], check=True)
    assert media.same_footage(media.signature(str(a), 15, 30), media.signature(str(b), 15, 30))
    assert not media.same_audio(media.audio_signature(str(a), 15, 30), media.audio_signature(str(b), 15, 30))
    assert media.same_audio(media.audio_signature(str(a), 15, 30), media.audio_signature(str(a), 17, 29))  # trimmed copy


def test_flat_frames_are_not_evidence():
    assert not media.same_footage([0] * 8, [0] * 8)


# ---------------------------------------------------------------- live
def test_live_session_clips_once_and_waits_for_the_ending_EC_LIVE_03_05(tmp_path, catalog, media_dir):
    stream = make_moment_video(media_dir / "stream.mp4", total=120, ev_start=70)
    seg_dir = tmp_path / "segs"
    seg_dir.mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(stream), "-c:v", "libx264", "-preset", "ultrafast",
                    "-force_key_frames", "expr:gte(t,n_forced*10)", "-c:a", "aac", "-f", "segment",
                    "-segment_time", "10", "-reset_timestamps", "1", str(seg_dir / "seg_%03d.ts")], check=True)
    segs = sorted(seg_dir.glob("seg_*.ts"))
    assert len(segs) >= 11
    st = Studio(data_dir=tmp_path / "data")
    pid = st.create_project("gaming/best-moment")["project_id"]     # footage with no streamer: a gameplay format
    p = st.project(pid)
    p.add_source(Source(url="https://twitch.tv/x", platform=Platform.TWITCH, kind=SourceKind.LIVE, title="x live",
                        meta={"live": True}))
    p.recipe = {**p.recipe, "live": {"segment_seconds": 10, "buffer_seconds": 60, "cooldown_seconds": 30}}
    st.start_live(pid, record=False)
    early = st.live_tick(pid, segs[:6])                     # first minute: nothing has happened yet
    during = st.live_tick(pid, segs[:8])                    # event at 70-72 s is at the live edge
    after = st.live_tick(pid, segs[:10])
    later = st.live_tick(pid, segs[:12])
    clips = early["new_clips"] + during["new_clips"] + after["new_clips"] + later["new_clips"]
    hits = [c for c in clips if c["stream_time"][0] <= 70 <= c["stream_time"][1]]
    assert len(hits) == 1, clips                            # clipped exactly once, after it finished
    assert Path(hits[0]["file"]).exists() and hits[0]["candidate_id"] in p.candidates
    assert st.stop_live(pid)["stopped"]


def test_format_that_needs_a_topic_says_so_EC_RES_09(catalog):
    assert discover.expand_queries(catalog["podcast/viral-clips"], {}) == []
    assert discover.expand_queries(catalog["podcast/viral-clips"], {"topic": "founders"}) == ["founders podcast", "founders interview"]
    assert discover.expand_queries(catalog["gaming/best-moment"], {})[0].startswith("GTA 6")   # format default fills in
    out = discover.run(catalog["podcast/viral-clips"], {}, {}, 5, {"youtube.search": lambda q: []})
    yt = next(c for c in out["coverage"] if c["platform"] == "youtube" and c["method"] == "search")
    assert yt["status"] == "blocked" and "topic" in yt["error"]


def test_unreadable_frame_is_skipped_EC_OCR_02():
    assert ocr.read_frame("/does/not/exist.mp4", 3.0) == []


def test_unreadable_live_segment_is_skipped_EC_LIVE_04(tmp_path, catalog):
    from clipforge.live import LiveSession
    bad = tmp_path / "seg_000.ts"
    bad.write_bytes(b"not a video")
    sess = LiveSession(Project(catalog["gaming/best-moment"], tmp_path / "p"), tmp_path / "work")
    assert sess.tick([bad]) == [] and sess.seen == [] and sess.stream_t == 0.0
