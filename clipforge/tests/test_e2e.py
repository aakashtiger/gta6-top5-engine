"""Full pipeline on synthetic footage: analyse -> judge -> timeline -> narrate -> render."""
import pytest

from clipforge import media, narration
from clipforge.models import Source
from clipforge.pipeline import Project
from clipforge.render import RenderOpts
from conftest import FakeLLM, make_moment_video, speech_words


@pytest.fixture(scope="module")
def three_streams(media_dir):
    out = []
    for i, ev in enumerate((14, 30, 44)):
        p = make_moment_video(media_dir / f"stream{i}.mp4", ev_start=ev)
        out.append((p, ev))
    return out


def small(recipe):
    return RenderOpts(aspect=recipe["aspect"], scale=0.25, framing=recipe.get("framing", "auto"), preset="ultrafast")


def test_single_moment_vertical_from_landscape(tmp_path, catalog, moment_video):
    r = catalog["gaming/best-moment"]
    p = Project(r, tmp_path)
    src = p.add_source(Source(url=str(moment_video), local_path=str(moment_video), creator="a", words=speech_words()))
    p.analyse(src)
    llm = FakeLLM()
    p.judge(llm)
    assert any(img for _, img in llm.calls), "judge must see frames, not only text"
    tls = p.build_timelines()
    assert len(tls) == 1 and len(tls[0].items) == 1
    it = tls[0].items[0]
    assert it.start < 30 < it.end
    rep = p.render(small(r))[0]
    info = media.probe(rep["path"])
    assert (info["width"], info["height"]) == (270, 480)
    assert info["has_audio"] and abs(info["duration"] - it.duration) < 0.5
    assert rep["items"][0]["framing"] == "fit"            # 16:9 into 9:16 never crops the action blind


def test_ranked_top5_with_hook_narration(tmp_path, catalog, three_streams):
    r = catalog["gaming/top5-moments"]
    p = Project(r, tmp_path, params={"game": "GTA 6", "topic": "chaos"})
    for i, (path, ev) in enumerate(three_streams):
        src = p.add_source(Source(url=str(path), local_path=str(path), creator=f"c{i}"))
        p.analyse(src)
    p.judge(None)                                          # no LLM: signal-only path must still work
    tls = p.build_timelines()
    assert len(tls[0].items) == 3                          # 3 distinct sources, never padded
    assert len({it.source_id for it in tls[0].items}) == 3
    assert [it.label[:2] for it in tls[0].items] == ["#3", "#2", "#1"]
    tls[0].hook = "Top 3 GTA 6 chaos moments."
    p.narrate(narration.ToneTTS())
    # the opening line is spoken over the peak-first cold open, not over the first clip
    assert tls[0].cold_open and tls[0].cold_open_audio
    assert all(not it.narration for it in tls[0].items)
    rep = p.render(small(r))[0]
    assert not rep["failed"]
    assert abs(rep["duration"] - tls[0].duration) < 1.0


def test_batch_never_reuses_events_and_never_pads_EC_SEL_02_03(tmp_path, catalog, three_streams):
    r = catalog["gaming/top5-moments"]
    p = Project(r, tmp_path, videos=2)
    for i, (path, _) in enumerate(three_streams):
        p.analyse(p.add_source(Source(url=str(path), local_path=str(path), creator=f"c{i}")))
    tls = p.build_timelines()
    ids = [it.candidate_id for tl in tls for it in tl.items]
    assert len(ids) == len(set(ids))
    for tl in tls:
        assert len({it.source_id for it in tl.items}) == len(tl.items)
        assert len(tl.items) >= r["items"]["min"]


def test_silent_source_still_renders_EC_MEDIA_02(tmp_path, catalog, silent_video):
    r = catalog["gaming/best-moment"]
    p = Project(r, tmp_path)
    p.analyse(p.add_source(Source(url=str(silent_video), local_path=str(silent_video))))
    p.build_timelines()
    rep = p.render(small(r))[0]
    assert "silent_source" in rep["items"][0]["flags"] and media.probe(rep["path"])["has_audio"]


def test_vertical_source_fills_frame(tmp_path, catalog, vertical_video):
    r = catalog["irl/funny-moments"]
    p = Project(r, tmp_path)
    p.analyse(p.add_source(Source(url=str(vertical_video), local_path=str(vertical_video))))
    p.build_timelines()
    rep = p.render(small(r))[0]
    assert rep["items"][0]["framing"] == "fill"


def test_wall_to_wall_narration_ducks_and_captions(tmp_path, catalog, moment_video):
    r = catalog["gaming/system-explainer"]
    p = Project(r, tmp_path)
    p.analyse(p.add_source(Source(url=str(moment_video), local_path=str(moment_video), words=speech_words())))
    tl = p.build_timelines()[0]
    tl.items[0].narration = "This is how the heist timer works. Watch the guard pattern reset."
    p.narrate(narration.ToneTTS())
    assert p.narration_words[tl.items[0].id]
    rep = p.render(small(r))[0]
    assert not rep["failed"] and "narration_truncated" not in rep["items"][0]["flags"]


def test_missing_download_fails_one_item_not_export_EC_RENDER_01_04(tmp_path, catalog, three_streams):
    r = catalog["gaming/top5-moments"]
    p = Project(r, tmp_path)
    for i, (path, _) in enumerate(three_streams):
        p.analyse(p.add_source(Source(url=str(path), local_path=str(path), creator=f"c{i}")))
    tl = p.build_timelines()[0]
    p.sources[tl.items[1].source_id].local_path = "/nope.mp4"
    rep = p.render(small(r))[0]
    missing = tl.items[1].source_id
    assert rep["failed"] and all(missing in f["error"] for f in rep["failed"])      # only clips from the missing file
    assert len(rep["failed"]) <= 2                                                   # the clip, and the cold open if cut from it
    assert media.probe(rep["path"])["duration"] > 0


def test_project_roundtrip(tmp_path, catalog, moment_video):
    r = catalog["gaming/best-moment"]
    p = Project(r, tmp_path, params={"game": "GTA 6"})
    p.analyse(p.add_source(Source(url=str(moment_video), local_path=str(moment_video), words=speech_words())))
    p.build_timelines()
    path = p.save()
    q = Project.load(path, catalog)
    assert q.timelines[0].items[0].start == p.timelines[0].items[0].start
    assert len(q.candidates) == len(p.candidates) and q.sources[next(iter(q.sources))].words
