"""Detection quality: signals + fusion. Each test names the edge case it guards."""
import json

import numpy as np
import pytest

from clipforge import fusion, media, signals
from clipforge.models import Candidate, Source, Word
from clipforge.recipes import RecipeError, load_catalog, tree


# ---------------------------------------------------------------- recipes
def test_catalog_loads_all_categories(catalog):
    t = tree(catalog)
    assert {"gaming", "podcast", "sports", "irl", "lifestyle"} <= set(t)
    assert "gaming/top5-moments" in catalog and catalog["gaming/top5-moments"]["archetype"] == "ranked_list"


def test_category_defaults_then_recipe_override(catalog):
    r = catalog["gaming/five-things"]
    assert r["framing"] == "fill"                       # recipe beats category default (facecam_split)
    assert r["signals"]["chat_velocity"] == 0.4         # recipe beats category (1.4)
    assert r["signals"]["heatmap"] == 1.2               # untouched global default survives


@pytest.mark.parametrize("bad,ec", [
    ({"archetype": "nope"}, "EC-RECIPE-01"),
    ({"archetype": "single_moment", "clip_seconds": {"min": 10, "max": 5}}, "EC-RECIPE-02"),
    ({"archetype": "single_moment", "signals": {"heatmap": -1}}, "EC-RECIPE-03"),
])
def test_bad_recipes_rejected(tmp_path, bad, ec):
    (tmp_path / "x.json").write_text(json.dumps({"category": "x", "recipes": [{"id": "r", **bad}]}))
    with pytest.raises(RecipeError):
        load_catalog(tmp_path)


def test_overlay_applies_learned_weights(tmp_path, catalog):
    import shutil
    from clipforge.recipes import RECIPE_DIR
    rd = tmp_path / "r"
    shutil.copytree(RECIPE_DIR, rd)
    ov = tmp_path / "ov"
    ov.mkdir()
    (ov / "gaming__best-moment.json").write_text(json.dumps({"signals": {"heatmap": 2.5}}))
    c = load_catalog(rd, ov)
    assert c["gaming/best-moment"]["signals"]["heatmap"] == 2.5
    assert c["gaming/top5-moments"]["signals"]["heatmap"] == catalog["gaming/top5-moments"]["signals"]["heatmap"]


# ---------------------------------------------------------------- signals
def test_flat_signal_is_zero_EC_SIG_01():
    assert signals.robust_norm(np.ones(100)).max() == 0


def test_constantly_loud_is_not_exciting_EC_SIG_02():
    sr = 16000
    loud = (np.random.default_rng(0).standard_normal(sr * 60) * 0.5).astype(np.float32)
    assert signals.audio_excitement(loud, sr, 60).max() < 0.3


def test_audio_burst_detected(moment_video):
    pcm = media.audio_pcm(moment_video)
    ex = signals.audio_excitement(pcm, 16000, 60)
    assert 29 <= int(np.argmax(ex)) <= 34


def test_chat_lag_shifts_earlier_EC_SIG_03():
    rng = np.random.default_rng(1)
    times = list(rng.uniform(0, 300, 600)) + list(rng.uniform(105, 110, 400))  # reaction at 105-110
    v = signals.chat_velocity(times, 300, lag_s=5)
    assert 98 <= int(np.argmax(v)) <= 106


def test_missing_audio_returns_zeros_EC_MEDIA_02(silent_video):
    pcm = media.audio_pcm(silent_video)
    assert pcm.size == 0
    assert signals.audio_excitement(pcm, 16000, 60).max() == 0


def test_heatmap_series_peaks():
    hm = [(i * 6.0, i * 6 + 6.0, 0.2) for i in range(10)]
    hm[5] = (30.0, 36.0, 1.0)
    s = signals.heatmap_series(hm, 60)
    assert 30 <= int(np.argmax(s)) <= 35


def test_motion_finds_event(moment_video):
    m = media.motion_series(moment_video, 60)
    assert 29 <= int(np.argmax(m)) <= 35


# ---------------------------------------------------------------- fusion
def test_fuse_drops_missing_signals_EC_FUSE_02():
    n = 60
    sig = {"audio_excitement": np.zeros(n), "chat_velocity": np.zeros(n), "heatmap": np.zeros(n)}
    sig["audio_excitement"][30] = 1.0
    curve, eff = fusion.fuse(sig, {"audio_excitement": 1.0, "chat_velocity": 5.0, "heatmap": 5.0})
    assert eff == {"audio_excitement": 1.0}             # absent chat/heatmap don't dilute
    assert curve.max() > 0.3


def test_calm_source_still_yields_best_moment_EC_FUSE_01():
    curve = np.full(60, 0.01, dtype=np.float32)
    curve[20] = 0.04
    assert fusion.find_peaks(curve, 5, 3) == [20]


def test_window_includes_setup_and_respects_length(catalog):
    r = catalog["gaming/top5-moments"]
    rules = fusion.WindowRules.from_recipe(r)
    curve = np.zeros(120, dtype=np.float32)
    curve[50:60] = np.linspace(0.2, 1.0, 10)            # rising edge = setup
    curve[60:63] = 0.8                                  # consequence
    s, e = fusion.build_window(curve, 59, rules, 120)
    assert s <= 52 and e >= 61                          # setup + consequence kept
    assert rules.clip_min <= e - s <= rules.clip_max


def test_window_clamped_at_media_edges_EC_CUT_03(catalog):
    rules = fusion.WindowRules.from_recipe(catalog["gaming/best-moment"])
    curve = np.zeros(30, dtype=np.float32)
    curve[1] = 1
    s, e = fusion.build_window(curve, 1, rules, 30)
    assert s == 0 and e <= 30 and e - s >= min(rules.clip_min, 30)


def test_snap_never_cuts_mid_word_EC_CUT_01_02(catalog):
    rules = fusion.WindowRules.from_recipe(catalog["gaming/best-moment"])
    words = [Word(9.8, 10.4, "hello"), Word(10.5, 11.0, "there."), Word(20.0, 20.6, "insane"),
             Word(24.9, 25.6, "really")]
    s, e, _ = fusion.snap_window(10.1, 25.2, 20.0, words, [], rules, 60)
    for w in words:
        assert not (w.start < s < w.end), "start inside a word"
        assert not (w.start < e < w.end), "end inside a word"


def test_sentence_strict_flags_EC_CUT_05(catalog):
    rules = fusion.WindowRules.from_recipe(catalog["podcast/viral-clips"])
    assert rules.sentence_strict


def test_source_shorter_than_clip_EC_SRC_01(catalog):
    src = Source(url="x", duration=4.0)
    sig = {"audio_excitement": np.ones(4, dtype=np.float32)}
    c = fusion.candidates_for_source(src, sig, catalog["podcast/viral-clips"])
    assert len(c) == 1 and "source_too_short" in c[0].flags


def test_end_to_end_detection_on_synthetic_moment(moment_source, catalog):
    import numpy as _np
    pcm = media.audio_pcm(moment_source.local_path)
    sig = signals.compute_all(moment_source, pcm, 16000, media.motion_series(moment_source.local_path, 60),
                              media.scene_cuts(moment_source.local_path))
    cands = fusion.candidates_for_source(moment_source, sig, catalog["gaming/best-moment"])
    best = cands[0]
    assert best.start < 30 < best.end and best.end >= 33, (best.start, best.end)
    assert "no way" in best.transcript
    assert _np.isclose(best.peak, 30, atol=4)


def test_select_suppresses_overlap_and_caps_creator_EC_SEL_01(catalog):
    r = catalog["gaming/top5-moments"]
    srcs = {f"s{i}": Source(url=f"u{i}", id=f"s{i}", creator="Bob" if i < 3 else f"c{i}") for i in range(6)}
    cands = [Candidate(f"s{i}", 10, 20, 15, score=1 - i * 0.1) for i in range(6)]
    cands.append(Candidate("s0", 12, 22, 17, score=0.99))     # overlaps s0's best
    picked = fusion.select(cands, srcs, 5, r)
    assert sum(1 for p in picked if srcs[p.source_id].creator == "Bob") <= r["sources"]["max_per_creator"]
    assert not any(fusion.iou(a, b) > 0.2 for a in picked for b in picked if a is not b)


def test_creator_cap_is_case_insensitive_EC_SEL_04(catalog):
    r = catalog["gaming/top5-moments"]
    srcs = {"a": Source(url="a", id="a", creator="Bob "), "b": Source(url="b", id="b", creator="bob"),
            "c": Source(url="c", id="c", creator="BOB")}
    picked = fusion.select([Candidate(k, 0, 10, 5, score=1) for k in srcs], srcs, 5, r)
    assert len(picked) == 2


def test_ordering_modes():
    cs = [Candidate("s", i, i + 5, i, score=s) for i, s in enumerate([0.5, 0.9, 0.1, 0.7])]
    assert [c.score for c in fusion.order_items(cs, "ascending_best_last")] == [0.1, 0.5, 0.7, 0.9]
    bfl = fusion.order_items(cs, "best_first_and_last")
    assert bfl[0].score == 0.7 and bfl[-1].score == 0.9
    assert [c.start for c in fusion.order_items(cs, "chronological")] == [0, 1, 2, 3]


def test_snap_repairs_short_clip_EC_CUT_06(moment_source, catalog):
    pcm = media.audio_pcm(moment_source.local_path)
    sig = signals.compute_all(moment_source, pcm, 16000, media.motion_series(moment_source.local_path, 60),
                              media.scene_cuts(moment_source.local_path))
    for rid in ("gaming/best-moment", "gaming/five-things", "gaming/top5-moments"):
        r = catalog[rid]
        best = fusion.candidates_for_source(moment_source, sig, r)[0]
        assert best.duration >= r["clip_seconds"]["min"] * 0.97, (rid, best.duration)
        assert best.duration <= r["clip_seconds"]["max"] * 1.25
        assert best.start < 31 < best.end
