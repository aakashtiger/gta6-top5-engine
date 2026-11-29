"""End-to-end orchestration: research -> ingest -> analyse -> judge -> timeline
-> narrate -> render -> (review) -> publish -> learn.

A Project is persisted as JSON after every stage, so any stage can be resumed,
re-run, or driven step by step from the UI or an MCP client.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import events, evidence, fusion, gates, judge, media, moments, narration, signals, timeline, watch
from . import profile as prof
from .models import Candidate, Source, Timeline, Word, from_dict, new_id, to_dict
from .render import RenderOpts, render_timeline


@dataclass
class Project:
    recipe: dict
    root: Path
    id: str = field(default_factory=lambda: new_id("proj"))
    params: dict = field(default_factory=dict)       # e.g. {"game": "GTA 6", "topic": "police"}
    videos: int = 1                                  # how many videos to make from this pool
    auto_publish: bool = False
    sources: dict[str, Source] = field(default_factory=dict)
    candidates: dict[str, Candidate] = field(default_factory=dict)
    timelines: list[Timeline] = field(default_factory=list)
    narration_words: dict[str, list[Word]] = field(default_factory=dict)
    renders: list[dict] = field(default_factory=list)
    log: list[str] = field(default_factory=list)
    _cache: dict = field(default_factory=dict, repr=False)
    rejected: object = field(default=None, repr=False)     # ledger.Rejections, injected by Studio

    @property
    def dir(self) -> Path:
        d = self.root / self.id
        d.mkdir(parents=True, exist_ok=True)
        return d

    # ------------------------------------------------------------ persistence
    def save(self) -> Path:
        p = self.dir / "project.json"
        p.write_text(json.dumps({
            "id": self.id, "recipe_id": self.recipe["id"], "params": self.params, "videos": self.videos,
            "auto_publish": self.auto_publish,
            "sources": {k: to_dict(v) for k, v in self.sources.items()},
            "candidates": {k: to_dict(v) for k, v in self.candidates.items()},
            "timelines": [to_dict(t) for t in self.timelines],
            "narration_words": {k: [to_dict(w) for w in v] for k, v in self.narration_words.items()},
            "renders": self.renders, "log": self.log[-200:],
        }, indent=1))
        return p

    @classmethod
    def load(cls, path: Path, catalog: dict) -> "Project":
        d = json.loads(Path(path).read_text())
        p = cls(recipe=catalog[d["recipe_id"]], root=Path(path).parent.parent, id=d["id"],
                params=d["params"], videos=d["videos"], auto_publish=d["auto_publish"])
        p.sources = {k: from_dict(Source, v) for k, v in d["sources"].items()}
        p.candidates = {k: from_dict(Candidate, v) for k, v in d["candidates"].items()}
        p.timelines = [from_dict(Timeline, t) for t in d["timelines"]]
        p.narration_words = {k: [Word(**w) for w in v] for k, v in d["narration_words"].items()}
        p.renders, p.log = d["renders"], d["log"]
        return p

    # ------------------------------------------------------------ stages
    def add_source(self, src: Source) -> Source:
        self.sources[src.id] = src
        return src

    def channels(self, src: Source, sr: int = 16000) -> tuple[dict, list[float], list[float]]:
        """All evidence for one source: intensity signals + content evidence. Cached per run."""
        if src.id in self._cache:
            return self._cache[src.id]
        info = media.probe(src.local_path)
        src.duration = src.duration or info["duration"]
        src.meta.setdefault("width", info["width"])
        src.meta.setdefault("height", info["height"])
        if not info["has_audio"]:
            self.log.append(f"{src.id}: no audio track, audio evidence disabled")     # EC-MEDIA-02
        pcm = media.audio_pcm(src.local_path, sr) if info["has_audio"] else np.zeros(0, np.float32)
        motion = media.motion_series(src.local_path, src.duration)
        cuts = media.scene_cuts(src.local_path)
        src.meta["cuts"] = cuts
        hists = media.histogram_series(src.local_path, src.duration)
        ch = signals.compute_all(src, pcm, sr, motion, cuts)
        keywords = sorted({k for m in moments.moment_types(self.recipe) for k in m.get("caption_keywords", [])})
        ev, topic_bounds = evidence.compute(src, src.duration, hists, keywords)
        ch.update(ev)
        ch["_motion_raw"] = motion
        self._cache[src.id] = (ch, cuts, topic_bounds)
        return self._cache[src.id]

    def analyse(self, src: Source, sr: int = 16000) -> list[Candidate]:
        """Profile the footage, then find moments the way this kind of footage needs."""
        ch, cuts, topic_bounds = self.channels(src, sr)
        src.profile = prof.classify(prof.features(src, ch, cuts), self.recipe["category"])
        cands = moments.find(src, ch, self.recipe, cuts, topic_bounds, src.profile)
        for c in cands:
            self.candidates[c.id] = c
        top = max((c.score for c in cands), default=0)
        types = sorted({c.moment_type for c in cands})
        self.log.append(f"{src.id}: profile {src.profile}, {len(cands)} candidates ({', '.join(types)}), top {top:.3f}")
        return cands

    def storyboard_packets(self) -> list[dict]:
        """One storyboard per long source, for an LLM to propose moments (server or user's own)."""
        out = []
        k = self.recipe["items"].get("default", self.recipe["items"]["max"]) * self.videos
        for src in self.sources.values():
            if not src.local_path or src.profile == "short_packaged":
                continue
            ch, _, _ = self.channels(src)
            system, user = moments.storyboard_prompt(src, ch, self.recipe, k)
            out.append({"source_id": src.id, "system": system, "prompt": user})
        return out

    def add_storyboard_picks(self, source_id: str, picks: list[dict]) -> list[Candidate]:
        src = self.sources[source_id]
        ch, cuts, topic_bounds = self.channels(src)
        bt = moments.beats(src, float(src.duration), cuts, topic_bounds, ch.get("_silence"))
        new = moments.picks_to_candidates(src, picks, self.recipe, bt)
        for c in new:
            if any(fusion.iou(c, o) > 0.6 and o.source_id == c.source_id for o in self.candidates.values()):
                # the heuristics already found it: boost the existing one instead of duplicating
                twin = max((o for o in self.candidates.values() if fusion.iou(c, o) > 0.6), key=lambda o: o.score)
                twin.score = round(min(1.0, twin.score + 0.15), 4)
                twin.flags.append("storyboard_agrees")
                continue
            self.candidates[c.id] = c
        return new

    def storyboard(self, llm: judge.LLM) -> int:
        added = 0
        for pkt in self.storyboard_packets():
            try:
                out = judge.parse_json(llm.complete("storyboard", pkt["system"], pkt["prompt"], max_tokens=2500))
                added += len(self.add_storyboard_picks(pkt["source_id"], out.get("picks", [])))
            except Exception as e:                                      # EC-MOM-07 storyboard model failed
                self.log.append(f"storyboard failed for {pkt['source_id']}: {e}")
        return added

    # ------------------------------------------------------------ watch (the eyes)
    HINT_CHANNELS = ("audio_excitement", "scene_activity", "visual_novelty", "chat_velocity", "heatmap",
                     "comment_marks", "ocr_event", "claim", "demonstrative", "speech_hook")

    def watch_plan(self, budget_per_source: int | None = None) -> list[tuple[Source, list]]:
        out = []
        for src in self.sources.values():
            if not src.local_path:
                continue
            ch, _, _ = self.channels(src)
            hint = np.max([ch[k] for k in self.HINT_CHANNELS if k in ch], axis=0)
            out.append((src, watch.plan_sheets(float(src.duration), hint, budget=budget_per_source)))
        return out

    def watch_packets(self, budget_per_source: int | None = None) -> list[dict]:
        """Contact sheets covering each source, for a vision model (server or the user's own)."""
        pkts = []
        for src, sheets in self.watch_plan(budget_per_source):
            for sh in sheets:
                path = watch.render_sheet(src.local_path, sh, self.dir / "watch" / src.id / f"sheet_{sh.index:04d}.jpg")
                pkts.append({"source_id": src.id, "sheet": sh.index, "start": sh.start, "end": sh.end,
                             "step": sh.step, "image": str(path), "system": watch.WATCH_SYSTEM,
                             "prompt": watch.sheet_prompt(src, sh, self.recipe)})
        return pkts

    def add_observations(self, source_id: str, sheet: dict, raw: dict | list) -> list[Candidate]:
        src = self.sources[source_id]
        sh = watch.Sheet(int(sheet.get("sheet", -1)), float(sheet["start"]), float(sheet["end"]), float(sheet.get("step", 1)))
        obs = watch.parse_observations(raw, sh)
        src.meta.setdefault("observations", []).extend(watch.to_dicts(obs))
        merged = watch.merge([watch.Observation(**o) for o in src.meta["observations"]])
        ch, cuts, topic_bounds = self.channels(src)
        bt = moments.beats(src, float(src.duration), cuts, topic_bounds, ch.get("_silence"))
        new = []
        existing_watch = [c for c in self.candidates.values() if c.source_id == source_id and c.origin == "watch"]
        for o in merged:
            c = events.to_candidate(src, o, self.recipe, bt)
            if any(fusion.iou(c, w) > 0.6 for w in existing_watch):
                continue                                                  # already have this event
            twins = [x for x in self.candidates.values()
                     if x.source_id == source_id and x.origin != "watch" and fusion.iou(c, x) > 0.4]
            if twins:                                                     # accelerators agree with the eyes
                c.score = round(min(1.0, c.score + 0.1), 4)
                c.flags.append("accelerators_agree")
            self.candidates[c.id] = c
            existing_watch.append(c)
            new.append(c)
        self.log.append(f"{source_id}: sheet {sh.index} -> {len(obs)} observations, {len(new)} new events")
        return new

    def watch(self, llm: judge.LLM, budget_per_source: int | None = None) -> int:
        added = 0
        for pkt in self.watch_packets(budget_per_source):
            try:
                raw = judge.parse_json(llm.complete("watch", pkt["system"], pkt["prompt"], [Path(pkt["image"])],
                                                    max_tokens=1500))
                added += len(self.add_observations(pkt["source_id"], pkt, raw))
            except Exception as e:                                        # EC-WATCH-05 one sheet failed
                self.log.append(f"watch failed on {pkt['source_id']} sheet {pkt['sheet']}: {e}")
        return added

    # ------------------------------------------------------------ qualify (frame gates, finalists only)
    def gate_modes(self) -> dict[str, str]:
        default = {"happening": "off", "boundaries": "advise", "claims": "off"}
        types = moments.moment_types(self.recipe)
        if self.recipe["archetype"] in ("ranked_list", "single_moment", "highlight_reel") and \
                any(m.get("shape") == "payoff_late" for m in types):
            default["happening"] = "enforce"
        if self.recipe["narration"] in ("between_items", "wall_to_wall"):
            default["claims"] = "enforce"
        return {**default, **self.recipe.get("qualify", {})}

    def qualify(self, cands: list[Candidate] | None = None) -> dict:
        modes = self.gate_modes()
        cands = cands if cands is not None else [c for c in self.candidates.values() if "judge_reject" not in c.flags]
        out = {"checked": 0, "failed": 0}
        for c in cands:
            if "qualified" in c.judge:
                continue
            src = self.sources[c.source_id]
            reports = {}
            h = c.judge.get("happening") or {}
            # moments without a watcher's anatomy: derive it from the evidence peak
            onset = h.get("onset", max(c.start, c.peak - 1.5))
            action = h.get("action", c.peak)
            consequence = min(c.end - 0.3, h.get("response", c.peak + 1.0))
            out_w, out_h = (9, 16) if self.recipe["aspect"] == "9:16" else (16, 9)
            sw, sh = src.meta.get("width") or 16, src.meta.get("height") or 9
            crop = min(1.0, (out_w / out_h) / (sw / sh))
            if modes["happening"] != "off":
                reports["happening"] = gates.happening(src.local_path, (c.start, c.end), onset, action,
                                                       max(consequence, action + 0.3), crop)
            if modes["boundaries"] != "off":
                reports["boundaries"] = gates.boundaries(src.local_path, (c.start, c.end))
            c.judge["gates"] = {k: {"passed": v["passed"], "failures": v["failures"]} for k, v in reports.items()}
            failed = [k for k, v in reports.items() if not v["passed"] and modes[k] == "enforce"]
            for k in failed:
                c.flags.append(f"gate_fail:{k}")
            c.judge["qualified"] = not failed
            out["checked"] += 1
            out["failed"] += bool(failed)
        return out

    def is_rejected(self, c: Candidate) -> bool:
        if self.rejected is None:
            return False
        src = self.sources[c.source_id]
        return self.rejected.find(src.url, c.judge.get("event_key", ""), src.meta.get("sha256", ""),
                                  (c.start, c.end)) is not None

    def shortlist(self) -> list[Candidate]:
        need = self.recipe["items"].get("default", self.recipe["items"]["max"]) * self.videos
        k = need * self.recipe["judge"].get("shortlist_factor", 3)
        return fusion.select(list(self.candidates.values()), self.sources, k,
                             {**self.recipe, "sources": {**self.recipe["sources"],
                                                         "max_per_source": max(3, self.recipe["sources"]["max_per_source"] * 3)}})

    def judge(self, llm: judge.LLM | None, with_sheets: bool = True) -> list[Candidate]:
        short = self.shortlist()
        sheets = {}
        if with_sheets and llm is not None:
            for c in short:
                s = self.sources[c.source_id]
                sheet = media.contact_sheet(s.local_path, c.start, c.end, self.dir / "sheets" / f"{c.id}.jpg")
                if sheet:
                    sheets[c.id] = sheet
        return judge.judge_candidates(short, self.recipe, llm, self.sources, sheets)

    def build_timelines(self) -> list[Timeline]:
        """Allocate distinct candidates to `videos` timelines; never reuse an event (EC-SEL-03)."""
        per = self.recipe["items"].get("default", self.recipe["items"]["max"])
        min_score = self.recipe["judge"].get("min_score", 0)
        judged_any = any("score" in c.judge for c in self.candidates.values())

        def ok(c: Candidate) -> bool:
            if "judge_reject" in c.flags or any(f.startswith("gate_fail:") for f in c.flags):
                return False
            if self.is_rejected(c):
                return False                                           # EC-LEDGER-03 permanent
            if "score" in c.judge:
                return c.judge["score"] >= min_score
            # EC-SEL-06 once a judge has run, unseen clips rank below rejected ones: exclude them
            return not judged_any
        pool = [c for c in self.candidates.values() if ok(c)]
        used: set[str] = set()
        self.timelines = []
        for _ in range(self.videos):
            avail = [c for c in pool if c.id not in used]
            picked = fusion.select(avail, self.sources, per, self.recipe)
            if len(picked) < self.recipe["items"]["min"]:
                self.log.append(f"only {len(picked)} usable moments left; stopped at "
                                f"{len(self.timelines)} videos")                       # EC-SEL-02 never pad
                break
            used |= {c.id for c in picked}
            ordered = fusion.order_items(picked, self.recipe["order"])
            tl = timeline.from_candidates(self.recipe, ordered)
            tl.hook = (ordered[-1].judge or {}).get("hook_line", "") if ordered else ""
            self.timelines.append(tl)
        return self.timelines

    def narrate(self, tts: narration.TTS, llm: judge.LLM | None = None) -> None:
        mode = self.recipe["narration"]
        if mode == "none":
            return
        wps = self.recipe["voice"].get("words_per_second", 3.0)
        for ti, tl in enumerate(self.timelines):
            if llm is not None:
                items = [{"id": it.id, "label": it.label, "seconds": round(it.duration, 1),
                          "word_budget": narration.word_budget(it.duration if mode == "wall_to_wall"
                                                               else min(it.duration, 4.0), wps),
                          "transcript": self.candidates[it.candidate_id].transcript[:600],
                          "judge_reason": self.candidates[it.candidate_id].judge.get("reason", "")}
                         for it in tl.items]
                sysmsg, user = narration.narration_prompt(self.recipe, items, self.params)
                try:
                    out = judge.parse_json(llm.complete("narration", sysmsg, user, max_tokens=2000))
                    tl.hook = out.get("hook") or tl.hook
                    lines = {x["id"]: x["line"] for x in out.get("items", [])}
                    for it in tl.items:
                        it.narration = lines.get(it.id, it.narration)
                except Exception as e:                                    # EC-NARR-03 bad LLM output
                    self.log.append(f"narration llm failed: {e}")
            if mode == "hook_only" and tl.items:
                tl.items[0].narration = tl.hook or tl.items[0].narration
                for it in tl.items[1:]:
                    it.narration = ""
            for it in tl.items:
                if not it.narration:
                    continue
                window = it.duration if mode == "wall_to_wall" else min(it.duration, 4.5)
                probs = narration.lint(it.narration, self.recipe["script"], window, wps)
                if probs:
                    self.log.append(f"{it.id} narration: {probs}")
                    words = it.narration.split()[: narration.word_budget(window, wps)]
                    it.narration = " ".join(words)                         # hard fit, logged
                path = self.dir / "voice" / f"{ti}_{it.id}.wav"
                path.parent.mkdir(exist_ok=True)
                _, words = tts.synth(it.narration, path)
                it.narration_audio = str(path)
                self.narration_words[it.id] = words
                if mode != "wall_to_wall":
                    it.native_gain = min(it.native_gain, 1.0)

    def render(self, opts: RenderOpts | None = None) -> list[dict]:
        opts = opts or RenderOpts(aspect=self.recipe["aspect"], framing=self.recipe.get("framing", "auto"),
                                  duck_gain=self.recipe["voice"].get("duck_gain", 0.25))
        self.renders = []
        for i, tl in enumerate(self.timelines):
            out = self.dir / "renders" / f"video_{i + 1:02d}_v{tl.version}.mp4"
            out.parent.mkdir(exist_ok=True)
            rep = render_timeline(tl, self.sources, out, opts, self.recipe["captions"], self.narration_words)
            rep["timeline_version"] = tl.version
            self.renders.append(rep)
        self.save()
        return self.renders
