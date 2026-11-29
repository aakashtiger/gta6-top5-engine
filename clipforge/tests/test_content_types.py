"""Moments in footage that has NO excitement, chat or streamer.

Each fixture is synthetic with a known answer. The audio is deliberately flat
(steady room tone) wherever the real-world content would be calm, so a pure
excitement detector would fail these tests.
"""
import subprocess
from pathlib import Path

import numpy as np
import pytest

from clipforge import evidence, moments, profile
from clipforge.models import Source, SourceKind, Word
from clipforge.pipeline import Project
from conftest import FakeLLM


def make_video(path: Path, segs: list[dict], w=320, h=180) -> Path:
    """segs: [{"d": seconds, "color": hex | "testsrc", "amp": noise amplitude}]"""
    v, a, labels = [], [], []
    for i, s in enumerate(segs):
        src = (f"testsrc2=s={w}x{h}:d={s['d']}:r=30" if s.get("color") == "testsrc"
               else f"color=c={s.get('color', '0x404040')}:s={w}x{h}:d={s['d']}:r=30")
        v.append(f"{src}[v{i}]")
        a.append(f"anoisesrc=d={s['d']}:a={s.get('amp', 0.03)}:r=48000[a{i}]")
        labels.append(f"[v{i}][a{i}]")
    fc = ";".join(v + a) + ";" + "".join(labels) + f"concat=n={len(segs)}:v=1:a=1[v][a]"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "nullsrc", "-filter_complex", fc,
                    "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                    str(path)], check=True)
    return path


def talk(lines: list[tuple[float, str]], filler_until: float, filler="so we have been using these every day at home.",
         wps=2.8) -> list[Word]:
    """Continuous speech: filler sentences, with given lines at exact times. Never overlaps."""
    words, t = [], 0.5
    queue = sorted(lines)

    def say(text, t):
        for tok in text.split():
            words.append(Word(round(t, 2), round(t + 0.6 / wps * 2, 2), tok))
            t += 1 / wps
        return t + 0.7

    while t < filler_until:
        nxt = queue[0][0] if queue else None
        filler_len = len(filler.split()) / wps + 0.7
        if nxt is not None and t + filler_len > nxt:
            t = say(queue.pop(0)[1], max(t, nxt))        # wait for the line, then say it
        else:
            t = say(filler, t)
    return words


def run(tmp_path, catalog, recipe_id, src):
    p = Project(catalog[recipe_id], tmp_path)
    p.add_source(src)
    cands = p.analyse(src)
    return p, src, sorted(cands, key=lambda c: c.score, reverse=True)


def overlaps(c, a, b):
    return c.start <= a and c.end >= b


# ---------------------------------------------------------------- kitchen finds: calm talk, product shown
@pytest.fixture(scope="module")
def kitchen(media_dir):
    path = make_video(media_dir / "kitchen.mp4", [{"d": 50}, {"d": 14, "color": "0xE08A2E"}, {"d": 56}])
    words = talk([(50.5, "Look at this peeler."), (52.5, "It costs $12 and peels a carrot in two seconds."),
                  (57.5, "You can see the skin comes off in one strip.")], 118)
    return Source(url=str(path), local_path=str(path), title="kitchen finds", words=words,
                  ocr=[(52.0, "Veggie Peeler $12", 0.5, 0.85), (54.0, "Veggie Peeler $12", 0.5, 0.85)])


def test_kitchen_demo_found_without_excitement_EC_MOM_08(tmp_path, catalog, kitchen):
    p, src, cands = run(tmp_path, catalog, "lifestyle/gadget-test", kitchen)
    best = cands[0]
    assert src.profile in ("talking", "narrated_broll")
    assert overlaps(best, 51, 60), (best.start, best.end, best.moment_type)
    assert best.moment_type in ("product_demo", "verdict")
    assert best.breakdown.get("audio_excitement", 0) < 0.05      # excitement played no part


# ---------------------------------------------------------------- cricket: scoreboard change
def cricket_source(path, crowd: bool):
    ocr = [(float(t), "IND 145/3", 0.12, 0.08) for t in range(0, 70, 3)]
    ocr += [(float(t), "IND 145/4", 0.12, 0.08) for t in range(70, 120, 3)]
    ocr.append((71.0, "WICKET", 0.5, 0.5))
    words = talk([(64.0, "He runs in, bowls, and that is through the gate!")], 118,
                 filler="good length outside off, played back to the bowler.")
    return Source(url=str(path), local_path=str(path), title="cricket", words=words, ocr=ocr)


@pytest.fixture(scope="module")
def cricket_video(media_dir):
    return make_video(media_dir / "cricket.mp4", [{"d": 64, "color": "0x2E7D32"}, {"d": 8, "color": "testsrc", "amp": 0.5},
                                                   {"d": 48, "color": "0x2E7D32"}])


@pytest.fixture(scope="module")
def cricket_quiet_video(media_dir):
    """Same match, crowd muted: only the scoreboard and commentary tell you."""
    return make_video(media_dir / "cricket_quiet.mp4", [{"d": 120, "color": "0x2E7D32"}])


def test_cricket_wicket_found_from_scoreboard_EC_EVID_02(tmp_path, catalog, cricket_video):
    p, src, cands = run(tmp_path, catalog, "sports/match-moment", cricket_source(cricket_video, True))
    assert src.profile == "sports_broadcast"
    best = cands[0]
    assert overlaps(best, 65, 71), (best.start, best.end)
    assert best.moment_type == "scoring_play"


def test_cricket_wicket_found_with_crowd_muted_EC_MOM_09(tmp_path, catalog, cricket_quiet_video):
    p, src, cands = run(tmp_path, catalog, "sports/match-moment", cricket_source(cricket_quiet_video, False))
    assert overlaps(cands[0], 65, 71), (cands[0].start, cands[0].end)


# ---------------------------------------------------------------- gameplay with no narrator
@pytest.fixture(scope="module")
def silent_gameplay(media_dir):
    path = make_video(media_dir / "gameplay.mp4", [{"d": 40, "color": "0x3355AA", "amp": 0.05},
                                                    {"d": 5, "color": "testsrc", "amp": 0.6},
                                                    {"d": 45, "color": "0x3355AA", "amp": 0.05}])
    return Source(url=str(path), local_path=str(path), title="gameplay no commentary")


def test_gameplay_without_streamer_EC_PROF_02(tmp_path, catalog, silent_gameplay):
    p, src, cands = run(tmp_path, catalog, "gaming/gameplay-moments", silent_gameplay)
    assert src.profile == "gameplay_raw"
    assert overlaps(cands[0], 40, 44), (cands[0].start, cands[0].end)
    assert cands[0].moment_type == "game_event"


# ---------------------------------------------------------------- podcast: complete thought, one topic
@pytest.fixture(scope="module")
def podcast(media_dir):
    path = make_video(media_dir / "podcast.mp4", [{"d": 200, "color": "0x553322"}])
    t1 = "we talked about the weather and gardening and growing tomatoes in small pots on balconies."
    t2 = "hiring engineers early means payroll grows before revenue and founders lose runway quickly."
    first = [w for w in talk([], 99.0, filler=t1) if w.end <= 99.6]
    second = [w for w in talk([(100.0, "The biggest mistake founders make is hiring too fast.")], 198, filler=t2)
              if w.start >= 100.0]
    words = first + second
    return Source(url=str(path), local_path=str(path), title="podcast ep 12", words=words)


def test_topic_boundary_detected(podcast):
    bounds = evidence.topic_boundaries(podcast.words, 200)
    assert any(90 <= b <= 110 for b in bounds), bounds


def test_podcast_clip_is_one_complete_thought_EC_MOM_03(tmp_path, catalog, podcast):
    p, src, cands = run(tmp_path, catalog, "podcast/hot-takes", podcast)
    assert src.profile == "talking"
    best = cands[0]
    assert 97 <= best.start <= 103, (best.start, best.end)        # opens on the strong line
    assert best.transcript.startswith("The biggest mistake")
    assert best.moment_type == "complete_thought"


# ---------------------------------------------------------------- car review: spec reveal
def test_car_review_spec_reveal(tmp_path, catalog, media_dir):
    path = make_video(media_dir / "car.mp4", [{"d": 150, "color": "0x222244"}])
    words = talk([(80.0, "It does zero to 60 in 3.9 seconds and costs $54,000."),
                  (84.0, "That is the cheapest car this fast you can buy.")], 148,
                 filler="the interior is comfortable and the seats feel supportive on long drives.")
    src = Source(url=str(path), local_path=str(path), title="car review", words=words)
    p, src, cands = run(tmp_path, catalog, "auto/review-clips", src)
    assert any(overlaps(c, 80.5, 86) and c.moment_type == "spec_or_price" for c in cands[:3]), \
        [(c.start, c.end, c.moment_type) for c in cands[:3]]


# ---------------------------------------------------------------- reels and shorts
def test_vertical_reel_used_whole_EC_PROF_01(tmp_path, catalog, media_dir):
    path = make_video(media_dir / "reel.mp4", [{"d": 2, "amp": 0.0}, {"d": 24, "color": "testsrc", "amp": 0.3},
                                                {"d": 2, "amp": 0.0}], w=180, h=320)
    src = Source(url=str(path), local_path=str(path), kind=SourceKind.SHORT, view_count=2_000_000,
                 meta={"width": 180, "height": 320})
    p, src, cands = run(tmp_path, catalog, "gaming/best-moment", src)
    assert src.profile == "short_packaged"
    whole = [c for c in cands if c.origin == "whole_short"]
    assert whole and whole[0].start >= 1.5 and whole[0].end <= 27.05  # dead edges trimmed (1 s tolerance)


def test_long_short_is_searched_inside_for_short_formats_EC_PROF_03(tmp_path, catalog, media_dir):
    path = make_video(media_dir / "long_reel.mp4", [{"d": 30}, {"d": 5, "color": "testsrc", "amp": 0.5}, {"d": 20}],
                      w=180, h=320)
    src = Source(url=str(path), local_path=str(path), kind=SourceKind.SHORT, meta={"width": 180, "height": 320})
    p, src, cands = run(tmp_path, catalog, "gaming/top5-moments", src)
    r = catalog["gaming/top5-moments"]
    assert all(c.duration <= r["clip_seconds"]["max"] * 1.25 for c in cands)
    assert overlaps(cands[0], 30.5, 34)


# ---------------------------------------------------------------- storyboard (LLM understanding)
def test_storyboard_describes_source(tmp_path, catalog, kitchen):
    p = Project(catalog["lifestyle/gadget-test"], tmp_path)
    p.add_source(kitchen)
    p.analyse(kitchen)
    pkts = p.storyboard_packets()
    assert pkts and "SAID:" in pkts[0]["prompt"] and "Veggie Peeler" in pkts[0]["prompt"]
    assert "product_demo" in pkts[0]["prompt"]


def test_storyboard_picks_snap_and_filter_EC_MOM_06(tmp_path, catalog, kitchen):
    p = Project(catalog["lifestyle/gadget-test"], tmp_path)
    p.add_source(kitchen)
    p.analyse(kitchen)
    before = len(p.candidates)
    new = p.add_storyboard_picks(kitchen.id, [
        {"start": 10.2, "end": 33.0, "moment_type": "verdict", "why": "x"},     # valid, novel
        {"start": 50, "end": 51, "moment_type": "product_demo"},                 # too short: dropped
        {"start": 500, "end": 530},                                               # out of range: dropped
        {"start": "abc", "end": 3},                                               # garbage: dropped
    ])
    assert len(new) == 1 and new[0].origin == "storyboard"
    for w in kitchen.words:                                                       # snapped, never mid-word
        assert not (w.start < new[0].start < w.end) and not (w.start < new[0].end < w.end)
    assert len(p.candidates) >= before


def test_storyboard_with_server_llm_and_failure_EC_MOM_07(tmp_path, catalog, kitchen):
    p = Project(catalog["lifestyle/gadget-test"], tmp_path)
    p.add_source(kitchen)
    p.analyse(kitchen)
    llm = FakeLLM(narration=None)
    llm.complete = lambda *a, **k: '{"picks": [{"start": 50.4, "end": 66, "moment_type": "product_demo"}]}'
    p.storyboard(llm)
    assert any("storyboard_agrees" in c.flags or c.origin == "storyboard" for c in p.candidates.values())
    p.storyboard(FakeLLM(fail=True))
    assert any("storyboard failed" in line for line in p.log)


# ---------------------------------------------------------------- pieces
def test_profiles():
    F = profile.Features
    assert profile.classify(F(1800, 0.8, 2, 0.01, 0.1, False, False, False, False)) == "talking"
    assert profile.classify(F(900, 0.7, 14, 0.03, 0.1, False, False, False, False)) == "narrated_broll"
    assert profile.classify(F(1200, 0.05, 20, 0.08, 0.6, False, False, False, False)) == "gameplay_raw"
    assert profile.classify(F(3600, 0.4, 10, 0.05, 0.5, False, True, False, False), "sports") == "sports_broadcast"
    assert profile.classify(F(7200, 0.5, 3, 0.03, 0.4, True, False, False, False)) == "stream"
    assert profile.classify(F(120, 0.3, 8, 0.03, 0.2, False, False, True, False)) == "short_packaged"
    assert profile.classify(F(300, 0.02, 1, 0.005, 0.05, False, False, False, False)) == "ambient"


def test_missing_evidence_never_penalises_EC_EVID_01():
    ch = evidence.ocr_channels([], 60)
    assert ch["ocr_event"].max() == 0 and ch["ocr_text"].max() == 0
    assert evidence.comment_density([], 60).max() == 0


def test_comment_marks_parsing_EC_EVID_03():
    marks = evidence.parse_comment_marks([{"text": "2:34 lol and 1:02:03", "like_count": 40},
                                          {"text": "99:99 nope", "like_count": 1}], duration=600)
    assert marks == [(154.0, 41.0)]                                      # 1:02:03 is past the end
    d = evidence.comment_density(marks, 600)
    assert 146 <= int(np.argmax(d)) <= 155                               # spread back toward the setup


def test_claim_and_demo_channels():
    ws = [Word(10, 10.3, "Look"), Word(10.3, 10.6, "at"), Word(10.6, 11, "this."),
          Word(20, 20.3, "It"), Word(20.3, 20.6, "costs"), Word(20.6, 21, "$40.")]
    ch = evidence.speech_channels(ws, 30)
    assert ch["demonstrative"][10] == 1 and ch["price"][20] == 1 and ch["claim"][20] > 0


def test_unknown_channel_in_recipe_rejected_EC_RECIPE_04(tmp_path):
    import json
    from clipforge.recipes import RecipeError, load_catalog
    (tmp_path / "x.json").write_text(json.dumps({"category": "x", "recipes": [{"id": "r", "archetype": "single_moment",
        "moment_types": [{"id": "m", "weights": {"excitment": 1}}]}]}))
    with pytest.raises(RecipeError):
        load_catalog(tmp_path)


def test_type_without_its_evidence_is_skipped_EC_MOM_01_02(catalog):
    """A podcast type on a silent source: nothing to score, so no candidates of that type."""
    src = Source(url="x", duration=60.0)
    ch = {"audio_excitement": np.zeros(60, np.float32), "_silence": np.ones(60, np.float32)}
    bt = moments.beats(src, 60.0, [20.0, 40.0], [], ch["_silence"])
    out = moments.score_windows(src, ch, bt, catalog["podcast/hot-takes"], "ambient", [])
    assert out == []


def test_storyboard_fits_context_on_ten_hour_stream_EC_MOM_05():
    d = 36000.0
    src = Source(url="x", duration=d, words=[Word(t, t + 0.3, "word") for t in np.arange(0, d, 5.0)])
    ch = {"audio_excitement": np.zeros(int(d), np.float32)}
    rows = moments.storyboard(src, ch).splitlines()
    assert len(rows) <= 401


def test_long_source_window_search_is_bounded_EC_MOM_04(catalog):
    import time
    d = 20000.0
    words = [Word(float(t), float(t) + 0.3, "point.") for t in np.arange(0, d, 2.0)]   # 10k sentence starts
    src = Source(url="x", duration=d, words=words)
    ch = {"claim": np.zeros(int(d), np.float32), "_silence": np.zeros(int(d), np.float32)}
    ch["claim"][5000:5010] = 1.0
    bt = moments.beats(src, d, [], [], ch["_silence"])
    t0 = time.time()
    out = moments.score_windows(src, ch, bt, catalog["podcast/hot-takes"], "talking", [])
    assert time.time() - t0 < 60 and out
