"""Captions, judge, timeline edits, narration, learning, publishing, ingest parsing."""
import json
from datetime import datetime, timezone

import numpy as np
import pytest

from clipforge import captions as cap
from clipforge import discover, ingest, judge, learn, narration, publish, timeline
from clipforge.models import (Candidate, PerformanceRecord, Platform, RightsBasis, Source,
                              SourceKind, Timeline, TimelineItem, Word)
from conftest import FakeLLM


# ---------------------------------------------------------------- captions
def test_chunks_respect_width_and_pauses():
    words = [Word(0, .3, "THIS"), Word(.3, .6, "IS"), Word(.6, 1.0, "INCREDIBLE"), Word(2.0, 2.3, "wow")]
    ch = cap.chunk_words(words, 1, 3, max_chars=10)
    assert all(len(c.text) <= 10 or len(c.words) == 1 for c in ch)
    assert ch[-1].text == "wow"                              # pause > 0.4 s breaks


def test_chunks_never_overlap_and_have_min_duration_EC_CAP_02():
    words = [Word(i * .1, i * .1 + .05, f"w{i}.") for i in range(10)]
    ch = cap.chunk_words(words)
    for a, b in zip(ch, ch[1:]):
        assert a.end <= b.start + 1e-9


def test_empty_asr_tokens_skipped_EC_CAP_01():
    assert cap.chunk_words([Word(0, .2, " "), Word(.2, .4, "")]) == []


def test_ass_escapes_override_braces():
    ass = cap.to_ass([cap.Chunk(0, 1, [Word(0, 1, "{\\b1}hack")])], 1080, 1920, {"style": "pop"})
    assert "{\\b1}" not in ass.split("[Events]")[1].replace("{\\fscx85", "")


def test_words_in_range_retimed_and_clipped_EC_CAP_03():
    ws = [Word(9.0, 10.02, "cut"), Word(10.5, 11.0, "in"), Word(19.9, 21.0, "edge")]
    out = cap.words_in_range(ws, 10.0, 20.0, offset=0)
    assert [w.text for w in out] == ["in", "edge"] and out[0].start == pytest.approx(0.5)


# ---------------------------------------------------------------- judge
def test_routing_covers_every_task():
    for t in ("research_plan", "transcript_scan", "vision_judge", "final_cut", "narration",
              "metadata", "caption_fix", "learning", "edit_intent"):
        assert judge.route(t)["model"].startswith("claude-")


def test_parse_verdict_tolerates_fences_and_trailing_commas_EC_JUDGE_01():
    v = judge.parse_verdict('Sure!\n```json\n{"score": 12, "verdict": "maybe", "trim": {"start_delta": -9},}\n```')
    assert v["score"] == 10 and v["verdict"] == "keep" and v["trim"]["start_delta"] == -3


def test_context_dependent_clip_capped_EC_JUDGE_03():
    assert judge.parse_verdict('{"score": 9, "needs_outside_context": true}')["score"] <= 4


def test_trim_never_removes_payoff_EC_JUDGE_04():
    c = Candidate("s", 10, 20, peak=10.5, score=1)
    judge.apply_verdict(c, {"score": 8, "verdict": "keep", "trim": {"start_delta": 3, "end_delta": 0}})
    assert c.start == 10                                    # trim refused, payoff kept


def test_provider_failure_keeps_signal_score_EC_JUDGE_02(catalog):
    c = Candidate("s", 10, 20, 15, score=0.7)
    judge.judge_candidates([c], catalog["gaming/best-moment"], FakeLLM(fail=True), {})
    assert c.score == 0.7 and any(f.startswith("judge_error") for f in c.flags)


# ---------------------------------------------------------------- timeline
def _tl(catalog, n=5):
    r = catalog["gaming/top5-moments"]
    cands = [Candidate(f"s{i}", 10, 20, 15, score=i) for i in range(n)]
    return r, timeline.from_candidates(r, cands), cands


def test_ranked_labels(catalog):
    _, tl, _ = _tl(catalog)
    assert [i.label for i in tl.items] == ["#5", "#4", "#3", "#2", "#1"]


def test_remove_below_minimum_refused_EC_TL_02(catalog):
    r, tl, _ = _tl(catalog, 3)
    with pytest.raises(timeline.EditError):
        timeline.remove(tl, tl.items[0].id, r)


def test_unknown_item_EC_TL_01(catalog):
    r, tl, _ = _tl(catalog)
    with pytest.raises(timeline.EditError):
        timeline.remove(tl, "nope", r)


def test_replace_locked_and_duplicate_EC_TL_03_04(catalog):
    r, tl, cands = _tl(catalog)
    timeline.lock(tl, tl.items[0].id)
    with pytest.raises(timeline.EditError):
        timeline.replace(tl, tl.items[0].id, Candidate("x", 0, 9, 4))
    with pytest.raises(timeline.EditError):
        timeline.replace(tl, tl.items[1].id, cands[3])


def test_every_edit_bumps_version_EC_TL_05(catalog):
    r, tl, _ = _tl(catalog)
    v = tl.version
    timeline.set_narration(tl, tl.items[0].id, "new line")
    timeline.move(tl, tl.items[0].id, 4)
    assert tl.version == v + 2 and len(tl.history) == 2


def test_trim_guards_EC_TL_06_07(catalog):
    r, tl, _ = _tl(catalog)
    srcs = {f"s{i}": Source(url="u", id=f"s{i}", duration=60) for i in range(5)}
    it = tl.items[0]
    with pytest.raises(timeline.EditError):
        timeline.trim(tl, it.id, srcs, r, start_delta=9.5)
    with pytest.raises(timeline.EditError):
        timeline.trim(tl, it.id, srcs, r, start_delta=6, peak=15)
    timeline.trim(tl, it.id, srcs, r, start_delta=-2, end_delta=1, peak=15)
    assert (it.start, it.end) == (8, 21) and it.narration_audio is None


# ---------------------------------------------------------------- narration
def test_lint_catches_house_rules_EC_NARR_01_02(catalog):
    rules = catalog["gaming/five-things"]["script"]
    probs = narration.lint("And then he jumps. Smash that like button and subscribe.", rules, 2.0)
    assert any("and then" in p for p in probs) and any("too long" in p for p in probs)
    assert narration.lint("He jumps the gap.", rules, 3.0) == []


def test_word_budget_and_even_timings():
    assert narration.word_budget(10, 3.0) == 27
    ws = narration.even_word_timings("one two three", 3.0, offset=1)
    assert ws[0].start == 1 and ws[-1].end == pytest.approx(4.0)


# ---------------------------------------------------------------- learning
def _rec(i, audio_item_holds: bool, recipe_id="gaming/top5-moments"):
    """3 items; the audio-heavy item either holds viewers or loses them."""
    rng = np.random.default_rng(i)
    items = [{"duration": 10, "breakdown": {"audio_excitement": 0.9, "heatmap": 0.1}},
             {"duration": 10, "breakdown": {"audio_excitement": 0.1, "heatmap": 0.2}},
             {"duration": 10, "breakdown": {"audio_excitement": 0.2, "heatmap": 0.1}}]
    ret = np.exp(-np.linspace(0, 1.2, 30)) + rng.normal(0, .005, 30)
    if audio_item_holds:
        ret[:10] = ret[:10] * 0 + np.linspace(1, .98, 10)     # flat = held
        ret[10:] = ret[10:] * .98
    return PerformanceRecord("p", "youtube", f"v{i}", recipe_id, views=1000, duration=30,
                             avg_view_seconds=15, retention=list(np.clip(ret, .01, 1)),
                             hours_since_publish=72, features={"items": items})


def test_learning_needs_enough_data_EC_LEARN_01(catalog):
    assert learn.propose_weights([_rec(i, True) for i in range(3)], catalog["gaming/top5-moments"]) is None


def test_young_videos_ignored_EC_LEARN_02(catalog):
    recs = [_rec(i, True) for i in range(20)]
    for r in recs:
        r.hours_since_publish = 5
    assert learn.propose_weights(recs, catalog["gaming/top5-moments"]) is None


def test_learning_moves_weight_toward_what_holds_and_is_bounded_EC_LEARN_03(catalog):
    r = catalog["gaming/top5-moments"]
    recs = [_rec(i, i % 4 != 0) for i in range(24)]
    p = learn.propose_weights(recs, r)
    assert p is not None
    old, new = r["signals"]["audio_excitement"], p["signals"]["audio_excitement"]
    assert new > old and new <= old * (1 + learn.MAX_STEP) + 1e-9


def test_overlay_history_and_core_aggregation_EC_LEARN_05(tmp_path):
    learn.write_overlay(tmp_path, "a/b", {"signals": {"heatmap": 1.3}, "_evidence": {}})
    p = learn.write_overlay(tmp_path, "a/b", {"signals": {"heatmap": 1.4}})
    body = json.loads(p.read_text())
    assert body["signals"]["heatmap"] == 1.4 and len(body["_history"]) == 2
    assert learn.core_proposal([{"signals": {"heatmap": 1.4}}] * 2) is None
    assert learn.core_proposal([{"signals": {"heatmap": v}} for v in (1.2, 1.4, 1.9)])["signals"]["heatmap"] == 1.4


# ---------------------------------------------------------------- publishing
def _tl_with(src_rights, recipe):
    srcs = {"a": Source(url="a", id="a", rights=src_rights, title="A")}
    tl = Timeline(recipe["id"], [TimelineItem("c", "a", 0, 30)])
    return tl, srcs


@pytest.mark.parametrize("rights,rid,blocked", [
    (RightsBasis.OWN, "gaming/best-moment", False),
    (RightsBasis.UNKNOWN, "gaming/best-moment", True),                # EC-RIGHTS-01
    (RightsBasis.TRANSFORMATIVE, "gaming/best-moment", True),         # EC-RIGHTS-02 hook_only
    (RightsBasis.TRANSFORMATIVE, "gaming/system-explainer", True),    # EC-RIGHTS-03 single source 100%
    (RightsBasis.LICENSED, "sports/top5-plays", False),
])
def test_rights_gate(catalog, rights, rid, blocked):
    tl, srcs = _tl_with(rights, catalog[rid])
    assert bool(publish.rights_gate(tl, srcs, catalog[rid])) == blocked


def test_schedule_spacing_EC_PUB_03():
    plan = publish.plan_schedule(5, ["youtube"], datetime(2026, 12, 1, 9, tzinfo=timezone.utc))
    times = [datetime.fromisoformat(p["at"]) for p in plan]
    assert all((b - a).total_seconds() >= 4 * 3600 for a, b in zip(times, times[1:]))


def test_platform_limits_EC_PUB_01_02():
    pub = publish.DryRunPublisher("instagram")
    assert pub.validate(publish.PostSpec("x.mp4", "", "d" * 3000, aspect="16:9"))
    with pytest.raises(publish.PublishError):
        publish.DryRunPublisher("youtube").upload(publish.PostSpec("x.mp4", "t" * 101, ""))


# ---------------------------------------------------------------- ingest / research
@pytest.mark.parametrize("url,plat", [
    ("https://www.youtube.com/watch?v=abc", Platform.YOUTUBE), ("https://youtu.be/abc", Platform.YOUTUBE),
    ("https://www.twitch.tv/videos/123", Platform.TWITCH), ("https://clips.twitch.tv/Foo", Platform.TWITCH),
    ("https://kick.com/x", Platform.KICK), ("https://www.instagram.com/reel/xyz/", Platform.INSTAGRAM),
    ("https://fb.watch/abc", Platform.FACEBOOK), ("https://x.com/u/status/1", Platform.X),
    ("https://twitter.com/u/status/1", Platform.X), ("https://www.reddit.com/r/gta6/comments/1", Platform.REDDIT),
    ("https://v.redd.it/abc", Platform.REDDIT), ("https://vimeo.com/1", Platform.UNKNOWN),
])
def test_detect_platform(url, plat):
    assert ingest.detect_platform(url) == plat


def test_bad_input_EC_SRC_02():
    with pytest.raises(ingest.IngestError):
        ingest.detect_platform("not a url")


def test_kind_detection():
    assert ingest.guess_kind("https://youtube.com/shorts/x") == SourceKind.SHORT
    assert ingest.guess_kind("u", {"is_live": True}) == SourceKind.LIVE
    assert ingest.guess_kind("u", {"duration": 7200}) == SourceKind.VOD


def test_info_to_source_reads_heatmap_and_zero_timestamp_EC_SRC_06():
    s = ingest.source_from_info("https://youtu.be/x", {"title": "t", "duration": 100, "uploader": "u",
                                "heatmap": [{"start_time": 0, "end_time": 5, "value": 0.4}], "timestamp": 0})
    assert s.heatmap == [(0.0, 5.0, 0.4)] and s.published_at == "1970-01-01T00:00:00Z"


def test_chat_parsers_skip_garbage_EC_CHAT_01(tmp_path):
    p = tmp_path / "c.json"
    p.write_text('{"replayChatItemAction": {"videoOffsetTimeMsec": "1500"}}\n{broken\n'
                 '{"replayChatItemAction": {"videoOffsetTimeMsec": "500"}}\n')
    assert ingest.parse_youtube_live_chat(p) == [0.5, 1.5]
    q = tmp_path / "r.json"
    q.write_text(json.dumps({"comments": [{"content_offset_seconds": 3}, {"content_offset_seconds": 1}]}))
    assert ingest.parse_twitch_rechat(q) == [1.0, 3.0]


def test_json3_word_timings(tmp_path):
    p = tmp_path / "s.json3"
    p.write_text(json.dumps({"events": [{"tStartMs": 1000, "dDurationMs": 2000,
                                         "segs": [{"utf8": "hello"}, {"utf8": " world", "tOffsetMs": 600}]}]}))
    ws = ingest.parse_json3(p)
    assert [w.text for w in ws] == ["hello", "world"] and ws[1].start == pytest.approx(1.6)


def test_research_dedupe_rank_and_reject_compilations_EC_RES_03_04():
    leads = [discover.Lead("https://y/1?t=3", "youtube", "crazy jump", views=50_000, creator_median_views=2000),
             discover.Lead("https://y/1", "youtube", "crazy jump", views=50_000),
             discover.Lead("https://y/2", "youtube", "TOP 10 COMPILATION", views=9_000_000),
             discover.Lead("https://y/3", "youtube", "ok clip", views=500_000, creator_median_views=1_000_000)]
    out = discover.dedupe_and_rank(leads)
    assert sum(1 for l in out if l.url.split("?")[0] == "https://y/1") == 1
    assert not any("COMPILATION" in l.title for l in out) and len(out) == 2
    assert out[0].url.startswith("https://y/1")               # small-channel outlier beats big-channel views


def test_query_expansion_missing_param_EC_RES_01(catalog):
    qs = discover.expand_queries({"research": {"queries": ["{game} clip", "{missing} x"]}}, {"game": "GTA 6"})
    assert qs == ["GTA 6 clip"]
