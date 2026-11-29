"""The gta6-top5-engine design, now in code: watch -> events -> qualify -> remember."""
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from clipforge import events, gates, judge, ledger, moments, watch
from clipforge.models import Source
from clipforge.pipeline import Project
from clipforge.service import Studio
from conftest import make_moment_video, speech_words


def ff(*a):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)


@pytest.fixture(scope="module")
def clips(media_dir):
    d = media_dir
    good = make_moment_video(d / "happening.mp4", total=12, ev_start=4)          # box moves 4-6 s, rests
    pan = d / "pan.mp4"                                                            # whole frame slides: camera move
    ff("-f", "lavfi", "-i", "smptebars=s=960x180:d=12:r=30", "-vf", "crop=320:180:x='t*50':y=0",
       "-c:v", "libx264", "-preset", "ultrafast", str(pan))
    dark = d / "dark.mp4"                                                          # a happening nobody can see
    ff("-f", "lavfi", "-i", "color=c=0x050505:s=320x180:d=12:r=30", "-f", "lavfi",
       "-i", "color=c=0x101010:s=40x22:d=12:r=30", "-filter_complex",
       "[0][1]overlay=x='if(lt(t,4),20,if(lt(t,6),20+(t-4)*120,260))':y=80", "-c:v", "libx264",
       "-preset", "ultrafast", str(dark))
    restless = d / "restless.mp4"                                                  # never settles
    ff("-f", "lavfi", "-i", "smptebars=s=320x180:d=12:r=30", "-f", "lavfi",
       "-i", "color=c=white:s=40x22:d=12:r=30", "-filter_complex",
       "[0][1]overlay=x='140+120*sin(t*6)':y=80", "-c:v", "libx264", "-preset", "ultrafast", str(restless))
    return {"good": str(good), "pan": str(pan), "dark": str(dark), "restless": str(restless)}


# ---------------------------------------------------------------- gates (happening.py thresholds)
def test_real_happening_passes(clips):
    r = gates.happening(clips["good"], (2.5, 9.0), onset=4.0, action=5.0, consequence=6.2)
    assert r["passed"], r["failures"]
    assert r["state_change"] >= gates.RULES["min_state_change"]


def test_camera_pan_is_not_a_happening_EC_GATE_03(clips):
    r = gates.happening(clips["pan"], (2.5, 9.0), 4.0, 5.0, 6.2)
    assert not r["passed"] and any("camera move" in f for f in r["failures"])      # EC-GATE-11
    assert r["camera_move"] > 0.9


def test_unreadable_dark_frame_fails_EC_GATE_04(clips):
    r = gates.happening(clips["dark"], (2.5, 9.0), 4.0, 5.0, 6.2)
    assert not r["passed"] and any("flat" in f or "black" in f for f in r["failures"])


def test_motion_that_never_settles_fails_EC_GATE_05_12(clips):
    """Oscillation: momentarily still at each swing end, and ends where it began.
    Fails on settle or on before/after (both true); the calibrated 0.78 settle ratio is kept."""
    r = gates.happening(clips["restless"], (2.5, 9.0), 4.0, 5.0, 6.2)
    good = gates.happening(clips["good"], (2.5, 9.0), 4.0, 5.0, 6.2)
    assert not r["passed"] and any("settles" in f or "before/after" in f for f in r["failures"])
    assert r["settle_run_s"] < good["settle_run_s"]


def test_declared_action_where_nothing_happens_EC_GATE_06(clips):
    r = gates.happening(clips["good"], (7.0, 11.5), onset=7.5, action=8.5, consequence=9.5)
    assert not r["passed"] and any("before/after" in f or "% of the window" in f for f in r["failures"])


def test_hard_cut_is_ignored_not_mistaken_for_action_EC_GATE_10(media_dir):
    p = media_dir / "cut_then_happening.mp4"
    ff("-f", "lavfi", "-i", "color=c=0x808080:s=320x180:d=2:r=30", "-i", str(make_moment_video(
        media_dir / "h2.mp4", total=8, ev_start=2)), "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
       "-map", "[v]", "-c:v", "libx264", "-preset", "ultrafast", str(p))
    r = gates.happening(str(p), (1.0, 8.5), onset=3.6, action=4.8, consequence=6.2)
    assert r["cuts_ignored"] >= 1 and r["passed"], r


def test_boundaries_EC_GATE_07_08(clips, media_dir):
    assert gates.boundaries(clips["good"], (1.0, 10.0))["passed"]
    black = media_dir / "black_start.mp4"
    ff("-f", "lavfi", "-i", "color=c=black:s=320x180:d=1:r=30", "-i", clips["good"], "-filter_complex",
       "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-c:v", "libx264", "-preset", "ultrafast", str(black))
    r = gates.boundaries(str(black), (0.0, 6.0))
    assert not r["passed"] and any("black" in f for f in r["failures"])


def test_numeric_claims_must_be_on_screen_EC_GATE_09():
    assert gates.claims("It costs $12 and peels in 2 seconds", ["Veggie Peeler $12", "2 sec"])["passed"]
    r = gates.claims("He made $301,200 on that sale", ["SALE $3,012"])
    assert not r["passed"] and "301200" in r["failures"][0].replace(",", "")


# ---------------------------------------------------------------- watch
def test_full_coverage_without_budget():
    sheets = watch.plan_sheets(600, None)
    assert sheets[0].start == 0 and sheets[-1].end == 600
    assert all(a.end == b.start for a, b in zip(sheets, sheets[1:]))


def test_budget_keeps_even_spread_for_quiet_footage_EC_WATCH_01():
    hints = np.zeros(3600, np.float32)
    hints[1800:1830] = 1.0                                   # one loud spot in an hour
    sheets = watch.plan_sheets(3600, hints, budget=15)
    assert len(sheets) == 15
    assert sheets[0].start <= 1800 < sheets[0].end           # hinted sheet watched first
    starts = sorted(s.start for s in sheets)
    assert starts[0] < 600 and starts[-1] > 3000             # quiet parts still covered


def test_sheet_render_and_stamps(clips, tmp_path):
    sh = watch.plan_sheets(12, None, per_sheet=12)[0]
    out = watch.render_sheet(clips["good"], sh, tmp_path / "s.jpg")
    assert out.exists() and out.stat().st_size > 2000


def test_watcher_output_validated_EC_WATCH_03():
    sh = watch.Sheet(3, 72.0, 96.0, 1.0)
    obs = watch.parse_observations({"observations": [
        {"start": 80, "end": 83, "subject": "white car", "what_changed": "the car flips onto its roof", "change": "physical"},
        {"start": 500, "end": 501, "what_changed": "claimed a time it never saw on this sheet"},
        {"start": 85, "what_changed": "crash"},                                   # a label, not an observation
        {"start": "x", "what_changed": "garbage time value here"},
        {"start": 90, "end": 88, "what_changed": "ends before it starts but swapped", "change": "weird"}]}, sh)
    assert [o.start for o in obs] == [80.0, 88.0]
    assert obs[1].change == "physical"                                            # unknown type normalised


def test_observations_split_across_sheets_merge_EC_WATCH_04():
    a = watch.Observation(22.0, 24.0, "the truck starts to tip over", "truck")
    b = watch.Observation(24.5, 27.0, "the truck lands on its side", "Truck")
    c = watch.Observation(40.0, 42.0, "a man runs away", "man")
    m = watch.merge([b, c, a])
    assert len(m) == 2 and m[0].start == 22.0 and m[0].end == 27.0


# ---------------------------------------------------------------- events (SOP 6 + 7)
def test_event_window_has_preroll_and_hold(catalog):
    o = watch.Observation(30.0, 32.0, "the box slides right and stops", "white box")
    s, e, flags = events.window(o, catalog["gaming/top5-moments"], 60, None)
    assert 28.0 <= s <= 29.0                                 # 1-2 s pre-roll before onset
    assert e >= 32.5 + 1.5                                   # hold the settled response >= 1.5 s
    assert events.event_key(o) == "white-box-box-slides-right"


def test_snap_only_lengthens_preroll_and_hold_EC_EVENT_02(catalog):
    o = watch.Observation(30.0, 32.0, "the box slides right and stops", "box")
    src = Source(url="x", duration=60.0, words=speech_words())
    bt = moments.beats(src, 60.0, [], [], None)
    s0, e0, _ = events.window(o, catalog["gaming/top5-moments"], 60, None)
    s, e, _ = events.window(o, catalog["gaming/top5-moments"], 60, bt)
    assert s <= s0 and e >= e0


def test_event_longer_than_format_is_flagged_EC_EVENT_01(catalog):
    o = watch.Observation(10.0, 40.0, "a long chase finally ends in a crash", "car")
    _, _, flags = events.window(o, catalog["gaming/top5-moments"], 60, None)
    assert "response_outside_cut" in flags


# ---------------------------------------------------------------- rubrics (code decides)
def test_moment_rubric_thresholds_EC_JUDGE_06():
    good = {"scores": {"surprise": 5, "payoff": 4, "clarity": 4, "novelty": 4, "crop_readability": 4},
            "setup": "x", "payoff_text": "y", "why_unexpected": "z"}
    score, ok, why = judge.evaluate("moment", good)
    assert ok and score == 8.4
    weak = {**good, "scores": {**good["scores"], "novelty": 3}}
    assert not judge.evaluate("moment", weak)[1]                       # every score must be >= 4
    lazy = {k: v for k, v in good.items() if k != "why_unexpected"}
    assert not judge.evaluate("moment", lazy)[1]


def test_story_review_no_zero_on_turn_change_promise():
    full = {f"q{i}": 2 for i in range(1, 11)}
    keys = ["q1_want", "q2_turn", "q3_setup_clear", "q4_visible_change", "q5_stake", "q6_specific",
            "q7_keeps_promise", "q8_ends_on_consequence", "q9_adds_meaning", "q10_discovery"]
    story = dict(zip(keys, [2] * 10))
    assert judge.evaluate("story", {"story": story})[1]
    assert not judge.evaluate("story", {"story": {**story, "q4_visible_change": 0}})[1]


def test_product_and_lesson_fields_required():
    story = {k: 2 for k in ["q1_want", "q2_turn", "q3_setup_clear", "q4_visible_change", "q5_stake",
                            "q6_specific", "q7_keeps_promise", "q8_ends_on_consequence", "q9_adds_meaning", "q10_discovery"]}
    v = {"story": story, "product": {"name": "peeler", "claim": "peels fast", "demo": "", "result": "skin off", "verdict": "buy"}}
    ok, why = judge.evaluate("product", v)[1:]
    assert not ok and "demo" in why[0]
    assert judge.parse_verdict(json.dumps(v), "product")["verdict"] == "reject"


# ---------------------------------------------------------------- ledger
@pytest.mark.parametrize("a,b", [
    ("https://www.youtube.com/watch?v=abc123&t=40", "https://youtu.be/abc123"),
    ("https://m.youtube.com/shorts/abc123", "https://youtube.com/watch?v=abc123"),
    ("https://www.twitch.tv/videos/99/", "https://twitch.tv/videos/99"),
])
def test_canonical_urls_EC_LEDGER_01(a, b):
    assert ledger.canonical(a) == ledger.canonical(b)


def test_rejection_by_url_hash_key_and_window_EC_LEDGER_02_03(tmp_path):
    r = ledger.Rejections(tmp_path / "rej.json")
    with pytest.raises(ValueError):
        r.add("https://youtu.be/x", "bad")
    r.add("https://youtu.be/x", "dark pileup, nothing readable", "night-pileup", "sha1", (100, 115))
    again = ledger.Rejections(tmp_path / "rej.json")                    # survives restart, no expiry
    assert again.find("https://www.youtube.com/watch?v=x", window=(102, 118))
    assert again.find("", file_sha="sha1", window=(101, 112))            # re-download, new link
    assert again.find("https://other.site/v", event_key="night-pileup")  # renamed upload
    assert again.find("https://youtu.be/x", window=(300, 315)) is None   # other moment, same video


def test_failure_recurrence_and_bounded_retries_EC_LEDGER_04(tmp_path):
    f = ledger.Failures(tmp_path / "f.jsonl")
    f.log("clip", "render failed at 12.5s for item ab12cd34ef", key="c1")
    row = f.log("clip", "render failed at 99.1s for item 77aa88bb99", key="c1")
    assert row["recurrence"] == 2 and f.recurring()
    assert not f.allow_retry("clip", "c1") and f.allow_retry("clip", "c2")


# ---------------------------------------------------------------- end to end: eyes + memory
class FakeEyes:
    """A vision model that reports what the sheets show (it 'sees' the box move at 30-32 s)."""

    def __init__(self):
        self.seen = []

    def complete(self, task, system, user, images=None, max_tokens=1200):
        self.seen.append((task, bool(images)))
        if task != "watch":
            return '{"score": 8, "verdict": "keep"}'
        import re
        s, e = map(float, re.search(r"SHEET \d+: (\d+)s to (\d+)s", user).groups())
        if s <= 30 < e:
            return json.dumps({"observations": [{"start": 30, "end": 32, "subject": "white box",
                               "before": "box at the left edge", "after": "box resting at the right edge",
                               "what_changed": "the white box slides across and stops at the right edge",
                               "change": "physical", "confidence": 0.9}]})
        return '{"observations": []}'


def test_watch_finds_event_and_it_qualifies(tmp_path, catalog, moment_video):
    p = Project(catalog["gaming/top5-moments"], tmp_path)
    src = p.add_source(Source(url=str(moment_video), local_path=str(moment_video), duration=60.0))
    p.analyse(src)
    eyes = FakeEyes()
    assert p.watch(eyes) == 1 and all(img for t, img in eyes.seen if t == "watch")
    c = next(c for c in p.candidates.values() if c.origin == "watch")
    assert c.start <= 29.0 and c.end >= 34.0 and c.judge["event_key"].startswith("white-box")
    assert "accelerators_agree" in c.flags                     # loudness and motion agree with the eyes
    p.qualify([c])
    assert c.judge["qualified"], c.judge["gates"]


def test_rejected_event_never_returns_across_projects(tmp_path, moment_video):
    st = Studio(data_dir=tmp_path)
    pid = st.create_project("gaming/best-moment")["project_id"]
    st.add_sources(pid, [str(moment_video)], rights="own")
    st.analyse(pid)
    v = st.build(pid)["videos"][0]
    item = v["items"][0]
    st.reject(pid, 0, item["item_id"], "starts after the action, nothing happens")
    pid2 = st.create_project("gaming/best-moment")["project_id"]   # fresh project, same footage
    st.add_sources(pid2, [str(moment_video)], rights="own")
    st.analyse(pid2)
    out = st.build(pid2)
    for vid in out["videos"]:
        for it in vid["items"]:
            assert not (it["start"] < item["end"] and it["end"] > item["start"]
                        and min(it["end"], item["end"]) - max(it["start"], item["start"]) >
                        0.5 * min(it["end"] - it["start"], item["end"] - item["start"]))


def test_undecodable_window_fails_cleanly_EC_GATE_02(clips):
    r = gates.happening(clips["good"], (11.9, 11.95), 11.9, 11.92, 11.94)
    assert not r["passed"] and "decode" in r["failures"][0]


def test_advise_mode_reports_without_excluding_EC_GATE_01(tmp_path, catalog, clips):
    r = {**catalog["gaming/best-moment"], "qualify": {"happening": "advise"}}
    p = Project(r, tmp_path)
    src = p.add_source(Source(url=clips["pan"], local_path=clips["pan"], duration=12.0))
    p.analyse(src)
    p.qualify()
    c = max(p.candidates.values(), key=lambda c: c.score)
    assert c.judge["gates"]["happening"]["passed"] is False
    assert not any(f.startswith("gate_fail") for f in c.flags)           # advised, not excluded


def test_sheet_render_failure_is_named_EC_WATCH_02(tmp_path):
    with pytest.raises(RuntimeError, match="sheet 0"):
        watch.render_sheet("/nope.mp4", watch.Sheet(0, 0, 24, 1.0), tmp_path / "x.jpg")


def test_one_failed_sheet_does_not_stop_watching_EC_WATCH_05(tmp_path, catalog, moment_video):
    p = Project(catalog["gaming/best-moment"], tmp_path)
    p.add_source(Source(url=str(moment_video), local_path=str(moment_video), duration=60.0))
    calls = {"n": 0}

    class Flaky:
        def complete(self, task, system, user, images=None, max_tokens=1200):
            calls["n"] += 1
            if calls["n"] == 1:
                raise ConnectionError("timeout")
            return '{"observations": []}'
    p.watch(Flaky())
    assert calls["n"] >= 2 and any("watch failed" in line for line in p.log)


def test_judged_clip_is_not_judged_twice_EC_JUDGE_05(catalog):
    from clipforge.models import Candidate
    from conftest import FakeLLM
    c = Candidate("s", 10, 20, 15, score=0.5, judge={"score": 8, "verdict": "keep"})
    llm = FakeLLM()
    judge.judge_candidates([c], catalog["gaming/best-moment"], llm, {})
    assert llm.calls == []
