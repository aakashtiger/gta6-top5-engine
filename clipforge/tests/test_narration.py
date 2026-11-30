"""Narration: how much, how fast, in what voice, in what style, and never on top of the payoff."""
import json

import pytest

from clipforge import media, metadata, narration, voices
from clipforge.models import Candidate, RightsBasis, Source, Word
from clipforge.pipeline import Project
from clipforge.render import RenderOpts
from clipforge.service import Studio, StudioError
from conftest import make_moment_video, speech_words


class RecordingTTS(narration.ToneTTS):
    """Tone voice that remembers which voice and speed each line was spoken with."""

    def __init__(self):
        super().__init__(3.0)
        self.calls = []

    def synth(self, text, out, voice="", speed=1.0):
        self.calls.append({"text": text, "voice": voice, "speed": speed})
        return super().synth(text, out, voice, speed)


class ScriptLLM:
    def __init__(self, lines=None, hook="Watch what he does next."):
        self.lines, self.hook, self.calls, self.prompts = lines or {}, hook, 0, []

    def complete(self, task, system, user, images=None, max_tokens=1200):
        if task == "metadata":
            return json.dumps({"title": "He Jumped The Gap And The Truck Did Not", "description": "A jump that should not work.", "hashtags": ["gta6", "stunts"]})
        self.calls += 1
        self.prompts.append((system, json.loads(user)))
        items = json.loads(user)["items"]
        return json.dumps({"hook": self.hook, "items": [{"id": i["id"], "line": self.lines.get(i["id"], f"So I tried it, but the truck was faster. It worked.")} for i in items]})


@pytest.fixture(scope="module")
def streams(media_dir):
    return [str(make_moment_video(media_dir / f"narr{i}.mp4", ev_start=ev)) for i, ev in enumerate((14, 30, 44))]


def project(tmp_path, catalog, rid, streams, n=3, **kw):
    p = Project(catalog[rid], tmp_path, params={"game": "GTA 6", "topic": "chaos"}, **kw)
    for i, path in enumerate(streams[:n]):
        p.analyse(p.add_source(Source(url=path, local_path=path, creator=f"creator{i}", rights=RightsBasis.OWN)))
    p.build_timelines()
    return p


# ---------------------------------------------------------------- settings
def test_settings_validation_EC_NARR_04_05():
    assert narration.validate_settings({"amount": "light", "speed": "1.2"}) == {"amount": "light", "speed": 1.2}
    for bad in ({"amount": "lots"}, {"speed": 3}, {"speed": 0.2}, {"volume": 1}, {"duck": 2}, {"cold_open": "maybe"}):
        with pytest.raises(narration.SettingsError):
            narration.validate_settings(bad)


def test_amount_changes_what_gets_narrated(tmp_path, catalog, streams):
    p = project(tmp_path, catalog, "gaming/top5-moments", streams)      # format default: one opening line
    tl = p.timelines[0]
    tts = RecordingTTS()
    p.narrate(tts)
    assert tl.cold_open and tl.cold_open_audio                           # the opening line sits on the cold open
    assert all(not it.narration for it in tl.items)

    p.narration.update({"amount": "light"})
    for it in tl.items:
        it.narration = ""
    p.narrate(RecordingTTS())
    assert all(it.narration.startswith("Number ") for it in tl.items)    # countdown lines, no model needed
    assert [it.narration.split(".")[0] for it in tl.items] == ["Number 3", "Number 2", "Number 1"]

    p.narration.update({"amount": "none"})
    p.narrate(RecordingTTS())
    assert all(not it.narration and not it.narration_audio for it in tl.items) and not tl.cold_open_audio


def test_light_narration_ends_before_the_action_EC_NARR_06(tmp_path, catalog, streams):
    p = project(tmp_path, catalog, "gaming/top5-moments", streams)
    p.narration.update({"amount": "light"})
    long_line = " ".join(["word"] * 60) + "."
    llm = ScriptLLM({it.id: long_line for it in p.timelines[0].items})
    p.narrate(RecordingTTS(), llm)
    wps = narration.wps_for(p.recipe, p.narration_settings())
    for it in p.timelines[0].items:
        c = p.candidates[it.candidate_id]
        lead = max(1.2, min(5.0, c.peak - it.start - 0.3))
        assert len(it.narration.split()) <= max(3, narration.word_budget(lead, wps)) + 1
        assert media.probe(it.narration_audio)["duration"] <= lead * 1.3 + 0.4     # voiced line fits before the payoff


def test_speed_changes_rate_and_budget(tmp_path, catalog, streams):
    p = project(tmp_path, catalog, "gaming/system-explainer", streams, n=1)
    it = p.timelines[0].items[0]
    it.narration, it.narration_by = "This is how the heist timer works and why the guard pattern resets each time.", "user"
    slow, fast = RecordingTTS(), RecordingTTS()
    p.narration["speed"] = 0.8
    p.narrate(slow)
    d_slow = media.probe(it.narration_audio)["duration"]
    p.narration["speed"] = 1.4
    p.narrate(fast)
    d_fast = media.probe(it.narration_audio)["duration"]
    assert slow.calls[-1]["speed"] == 0.8 and fast.calls[-1]["speed"] == 1.4
    assert d_fast < d_slow * 0.7
    assert narration.wps_for(p.recipe, {"speed": 1.4}) == pytest.approx(4.2)


# ---------------------------------------------------------------- voices
def test_voice_rotation_and_per_clip_override_EC_VOICE_01(tmp_path, catalog, streams):
    p = project(tmp_path, catalog, "gaming/top5-moments", streams)
    p.narration.update({"amount": "light", "voices": ["tone-a", "tone-b"], "cold_open": "off"})
    p.timelines[0].cold_open = None
    p.timelines[0].items[2].voice = "en-GB-RyanNeural"
    tts = RecordingTTS()
    p.narrate(tts)
    assert [c["voice"] for c in tts.calls] == ["tone-a", "tone-b", "en-GB-RyanNeural"]
    assert narration.ToneTTS.pitch("tone-a") != narration.ToneTTS.pitch("tone-b")


def test_voice_pick_order():
    rv = {"voice": "en-US-AndrewMultilingualNeural", "provider": "edge"}
    assert voices.pick("", 0, {}, rv) == ("edge", "en-US-AndrewMultilingualNeural")
    assert voices.pick("", 0, {"voice": "onyx"}, rv) == ("openai", "onyx")
    assert voices.pick("", 3, {"voices": ["af_heart", "nova"]}, rv) == ("openai", "nova")
    assert voices.pick("tone-b", 0, {"voices": ["af_heart"]}, rv) == ("tone", "tone-b")
    assert voices.pick("some-eleven-id", 0, {"provider": "elevenlabs"}, rv) == ("elevenlabs", "some-eleven-id")


def test_catalog_reports_what_is_ready():
    cat = voices.catalog({"openai"})
    by = {v["id"]: v for v in cat}
    assert by["tone-a"]["ready"] and by["onyx"]["ready"]
    assert len({v["provider"] for v in cat}) >= 4 and len({v["gender"] for v in cat}) >= 2
    assert all(v["locale"].startswith("hi") or "Multilingual" in v["id"] or v["locale"] in ("multi", "none")
               for v in voices.catalog(language="hi"))


def test_failed_voice_does_not_sink_the_video_EC_VOICE_02(tmp_path, catalog, streams):
    p = project(tmp_path, catalog, "gaming/top5-moments", streams)
    p.narration.update({"amount": "light"})

    class Broken(narration.ToneTTS):
        def synth(self, text, out, voice="", speed=1.0):
            if "Number 2" in text:
                raise ConnectionError("voice service down")
            return super().synth(text, out, voice, speed)
    p.narrate(Broken())
    flags = [it.flags for it in p.timelines[0].items]
    assert "voice_failed" in flags[1] and p.timelines[0].items[0].narration_audio
    rep = p.render(RenderOpts(aspect="9:16", scale=0.25, preset="ultrafast"))[0]
    assert not rep["failed"]


# ---------------------------------------------------------------- scripts
def test_script_style_follows_the_format(catalog):
    assert narration.style_for(catalog["gaming/top5-moments"]) == "countdown"
    assert narration.style_for(catalog["gaming/five-things"]) == "lesson"
    assert narration.style_for(catalog["lifestyle/kitchen-finds"]) == "product"
    assert narration.style_for(catalog["sports/top5-plays"]) == "sports_call"
    assert narration.style_for(catalog["gaming/system-explainer"]) == "explainer"
    assert narration.style_for(catalog["auto/review-clips"]) == "commentary"


def test_prompt_carries_clip_facts_tone_and_language(tmp_path, catalog, streams):
    p = project(tmp_path, catalog, "gaming/five-things", streams)
    for it in p.timelines[0].items:
        p.candidates[it.candidate_id].judge["happening"] = {"observation": "the truck tips onto its side"}
    p.narration.update({"tone": "dry humour", "language": "hi"})
    llm = ScriptLLM()
    p.write_scripts(llm)
    system, user = llm.prompts[0]
    assert "CLAIM, SETUP" in system and "dry humour" in system and "write in hi" in system
    assert user["items"][0]["observation"] == "the truck tips onto its side" and user["items"][0]["word_budget"] > 0


def test_fallback_lines_without_a_model_EC_NARR_07(tmp_path, catalog, streams):
    assert narration.fallback_line("product", {"product": {"name": "Veggie peeler", "demo": "peels a carrot in one strip", "verdict": "worth it"}}) \
        == "Veggie peeler. peels a carrot in one strip. worth it."
    assert narration.fallback_line("lesson", {"lesson": {"trigger": "If the car flips", "how": "call the tow truck", "result": "it comes back upright"}}) \
        == "If the car flips. call the tow truck. it comes back upright."
    assert narration.fallback_line("commentary", {"observation": "the box slides across and stops"}) == "The box slides across and stops."
    p = project(tmp_path, catalog, "gaming/system-explainer", streams, n=1)      # full narration, nothing to say
    p.write_scripts(None)
    assert "needs_script" in p.timelines[0].items[0].flags


def test_lines_are_written_once_and_user_lines_never_replaced(tmp_path, catalog, streams):
    p = project(tmp_path, catalog, "gaming/five-things", streams)
    tl = p.timelines[0]
    llm = ScriptLLM()
    p.write_scripts(llm)
    first = [it.narration for it in tl.items]
    p.write_scripts(llm)
    assert llm.calls == 1 and [it.narration for it in tl.items] == first          # no rewrite, no second model call
    tl.items[1].narration, tl.items[1].narration_by = "My own line about the tow truck.", "user"
    p.write_scripts(llm, regenerate=True)
    assert llm.calls == 2 and tl.items[1].narration == "My own line about the tow truck."


def test_unproven_numbers_removed_from_scripts_EC_NARR_09(tmp_path, catalog, streams):
    p = project(tmp_path, catalog, "gaming/five-things", streams)
    tl = p.timelines[0]
    src = p.sources[tl.items[0].source_id]
    src.ocr = [(tl.items[0].start + 1, "$5,000", 0.5, 0.5)]
    llm = ScriptLLM({tl.items[0].id: "The safe holds $5,000. It took 45 minutes to crack.",
                     tl.items[1].id: "He made $301,200 on that sale."})
    p.write_scripts(llm)
    assert "$5,000" in tl.items[0].narration and "45" not in tl.items[0].narration
    assert "claim_removed" in tl.items[0].flags and "301" not in tl.items[1].narration


def test_fit_keeps_whole_sentences_EC_NARR_08():
    assert narration.fit_text("One two three. Four five six seven. Eight.", 4) == ("One two three.", True)
    assert narration.fit_text("Short one.", 10) == ("Short one.", False)
    text, cut = narration.fit_text("a very long single sentence that cannot fit at all", 4)
    assert cut and len(text.split()) == 4 and text.endswith(".")


def test_overlong_audio_is_sped_up_not_cut(tmp_path):
    out, words = narration.ToneTTS(3.0).synth("one two three four five six seven eight nine", tmp_path / "v.wav")
    before = media.probe(out)["duration"]
    words2, flags = narration.fit_audio(out, words, before * 0.85)
    assert "narration_sped_up" in flags and media.probe(out)["duration"] < before
    assert words2[-1].end < words[-1].end
    _, flags = narration.fit_audio(out, words2, 0.5)
    assert "narration_overruns" in flags                                            # beyond 1.25x it is flagged, not mangled


# ---------------------------------------------------------------- cold open (STORYTELLING 3.7)
def test_cold_open_is_the_same_events_payoff(tmp_path, catalog, streams):
    p = project(tmp_path, catalog, "gaming/top5-moments", streams)
    tl = p.timelines[0]
    best = max((p.candidates[it.candidate_id] for it in tl.items), key=lambda c: c.score)
    co = tl.cold_open
    assert co and co["candidate_id"] == best.id                                    # never a different clip
    assert best.start <= co["start"] and co["end"] <= best.end and 1.8 <= co["end"] - co["start"] <= 3.0
    assert co["start"] <= best.peak <= co["end"]
    p.narrate(RecordingTTS())
    rep = p.render(RenderOpts(aspect="9:16", scale=0.25, preset="ultrafast"))[0]
    assert rep["items"][0]["item"] == "cold_open" and abs(rep["duration"] - tl.duration) < 1.0


def test_cold_open_can_be_turned_off_and_skips_talking_formats(tmp_path, catalog, streams):
    st = Studio(data_dir=tmp_path, tts_cfg={"provider": "tone"})
    pid = st.create_project("gaming/top5-moments")["project_id"]
    st.add_sources(pid, streams, rights="own")
    st.analyse(pid)
    st.build(pid)
    assert st.timeline_view(pid, 0)["cold_open"]
    out = st.narration_settings(pid, {"cold_open": "off"})
    assert out["cold_open"] is False and st.timeline_view(pid, 0)["cold_open"] is None
    assert not Project(catalog["podcast/viral-clips"], tmp_path).cold_open_wanted()


# ---------------------------------------------------------------- service
def test_service_settings_flow_and_warning(tmp_path, streams):
    st = Studio(data_dir=tmp_path, tts_cfg={"provider": "tone"})
    pid = st.create_project("gaming/top5-moments")["project_id"]
    st.add_sources(pid, streams, rights="transformative")
    st.analyse(pid)
    st.build(pid)
    v0 = st.timeline_view(pid, 0)["version"]
    out = st.narration_settings(pid, {"amount": "light", "speed": 1.2, "voices": ["tone-a", "tone-b"]})
    assert out["effective_amount"] == "light" and out["format_default"] == "hook" and out["script_style"] == "countdown"
    assert st.timeline_view(pid, 0)["version"] > v0                                # renders are now stale
    view = st.preview_script(pid)["videos"][0]
    assert all(i["narration"] for i in view["items"]) and all(i["written_by"] == "auto" for i in view["items"])
    st.edit(pid, 0, "narration", {"item_id": view["items"][0]["item_id"], "text": "My line."})
    st.edit(pid, 0, "voice", {"item_id": view["items"][1]["item_id"], "voice": "tone-b"})
    view = st.timeline_view(pid, 0)
    assert view["items"][0]["written_by"] == "user" and view["items"][1]["voice"] == "tone-b"
    off = st.narration_settings(pid, {"amount": "none"})
    assert "blocked" in off["warning"]
    st.render(pid, RenderOpts(aspect="9:16", scale=0.25, preset="ultrafast"))
    assert st.publish(pid, ["youtube"], dry_run=True)["blocked"]                   # third-party footage, no commentary
    with pytest.raises(StudioError):
        st.narration_settings(pid, {"speed": 9})


# ---------------------------------------------------------------- titles and descriptions
def test_metadata_fallback_is_a_sentence_with_credits_EC_META_01():
    recipe = {"category": "gaming", "archetype": "ranked_list", "label": "Top 5 moments"}
    items = [{"label": "#2 Bank escape", "score": 6, "happening": "the van clips a hydrant and spins"},
             {"label": "#1 Roof jump", "score": 9, "happening": "the bike clears the gap and lands on the truck"}]
    m = metadata.build(recipe, {"game": "GTA 6"}, items, "", [{"creator": "KaiC", "rights": "transformative"},
                                                              {"creator": "me", "rights": "own"}, {"creator": "kaic", "rights": "licensed"}])
    assert m["title"] == "The bike clears the gap and lands on the truck" and not m["problems"]
    assert m["description"].endswith("Clips: KaiC") and "GTA6" in m["hashtags"]
    assert metadata.lint_title("GTA 6 CRAZY MOMENTS") and metadata.lint_title("") and not metadata.lint_title("He Said Bye. Then This.")


def test_bad_model_title_falls_back_EC_META_02():
    class Lazy:
        def complete(self, *a, **k):
            return '{"title": "GTA 6 Funny Moments", "description": "x", "hashtags": []}'
    recipe = {"category": "gaming", "archetype": "single_moment", "label": "Best moment"}
    m = metadata.build(recipe, {}, [{"label": "tank", "score": 5, "happening": "the tank drives off the pier"}], "", [], Lazy())
    assert m["title"] == "The tank drives off the pier"


def test_render_writes_metadata_and_it_can_be_edited(tmp_path, streams):
    st = Studio(data_dir=tmp_path, llm=None, tts_cfg={"provider": "tone"})
    pid = st.create_project("gaming/best-moment")["project_id"]
    st.add_sources(pid, streams[:1], rights="own")
    st.analyse(pid)
    st.build(pid)
    st.render(pid, RenderOpts(aspect="9:16", scale=0.25, preset="ultrafast"))
    v = st.timeline_view(pid, 0)
    assert v["title"] and v["title"] != "New video"
    out = st.set_metadata(pid, 0, title="He Did Not See The Truck", hashtags=["#gta6", "fails"])
    assert out["hashtags"] == ["gta6", "fails"] and not out["problems"]
    with pytest.raises(StudioError):
        st.set_metadata(pid, 0, title="  ")


def test_opening_line_uses_the_real_clip_count(tmp_path, catalog, streams):
    p = project(tmp_path, catalog, "gaming/top5-moments", streams)       # only 3 usable moments
    p.write_scripts(None)
    assert p.timelines[0].hook == "Top 3 GTA 6 chaos moments."
    assert narration.fallback_line("countdown", {"label": "", "rank": 2}) == "Number 2."
