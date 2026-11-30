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

from . import events, evidence, fusion, gates, judge, media, moments, narration, ocr, signals, timeline, voices, watch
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
    narration: dict = field(default_factory=dict)        # user narration settings (narration.DEFAULT_SETTINGS)
    published: list[dict] = field(default_factory=list)  # receipts
    research_log: list[dict] = field(default_factory=list)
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
            "renders": self.renders, "log": self.log[-200:], "narration": self.narration,
            "published": self.published, "research_log": self.research_log[-20:],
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
        p.narration, p.published = d.get("narration", {}), d.get("published", [])
        p.research_log = d.get("research_log", [])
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
        if not src.ocr and ocr.enabled() and ocr.wanted(self.recipe) and ocr.available() \
                and not src.meta.get("ocr_done"):
            src.ocr = ocr.scan(src.local_path, float(src.duration))       # only for formats that use on-screen text
            src.meta["ocr_done"] = True
            self.log.append(f"{src.id}: read {len(src.ocr)} on-screen text items")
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
            picked = self._drop_reposts(fusion.select(avail, self.sources, per * 2, self.recipe))[:per]
            if len(picked) < self.recipe["items"]["min"]:
                self.log.append(f"only {len(picked)} usable moments left; stopped at "
                                f"{len(self.timelines)} videos")                       # EC-SEL-02 never pad
                break
            used |= {c.id for c in picked}
            ordered = fusion.order_items(picked, self.recipe["order"])
            tl = timeline.from_candidates(self.recipe, ordered)
            best = max(ordered, key=lambda c: c.score) if ordered else None
            tl.hook = (best.judge or {}).get("hook_line", "") if best else ""
            tl.cold_open = self._cold_open(best) if best else None
            self.timelines.append(tl)
        return self.timelines

    # ------------------------------------------------------------ editorial helpers
    def _signature(self, c: Candidate) -> tuple | None:
        src = self.sources[c.source_id]
        if not src.local_path:
            return None
        key = ("sig", c.id)
        if key not in self._cache:
            self._cache[key] = (media.signature(src.local_path, c.start, c.end),
                                media.audio_signature(src.local_path, c.start, c.end))
        return self._cache[key]

    def _same_event(self, a: Candidate, b: Candidate) -> bool:
        """Reposts share picture AND sound. Picture alone is not enough: two podcast episodes on
        one set, or two moments in one game scene, look the same but are different events."""
        sa, sb = self._signature(a), self._signature(b)
        if not sa or not sb or not media.same_footage(sa[0], sb[0]):
            return False
        if len(sa[1]) and len(sb[1]):
            return media.same_audio(sa[1], sb[1])
        return False                                       # no audio to confirm with: do not guess (EC-SEL-08)

    def _drop_reposts(self, picked: list[Candidate]) -> list[Candidate]:
        """The same event reposted by different channels must appear once (EC-SEL-07)."""
        kept: list[Candidate] = []
        for c in picked:
            twin = next((k for k in kept if k.source_id != c.source_id and self._same_event(c, k)), None)
            if not twin:
                kept.append(c)
                continue
            keep, drop = (c, twin) if self._more_original(c, twin) else (twin, c)
            if keep is c:
                kept[kept.index(twin)] = c
            drop.flags.append(f"repost_of:{keep.id}")
            self.log.append(f"{drop.id} is the same footage as {keep.id}; kept the likelier original "
                            f"({self.sources[keep.source_id].creator or self.sources[keep.source_id].title})")
        return kept

    def _more_original(self, a: Candidate, b: Candidate) -> bool:
        """Earlier upload wins; then higher resolution; else keep what we had (EC-SEL-09)."""
        sa, sb = self.sources[a.source_id], self.sources[b.source_id]
        if sa.published_at and sb.published_at and sa.published_at != sb.published_at:
            return sa.published_at < sb.published_at
        ha, hb = sa.meta.get("height") or 0, sb.meta.get("height") or 0
        return ha > hb

    def cold_open_wanted(self) -> bool:
        pref = self.narration.get("cold_open", "auto")
        if pref != "auto":
            return pref == "on"
        return bool(self.recipe.get("cold_open", self.recipe["archetype"] in ("ranked_list", "listicle")))

    def _cold_open(self, best: Candidate) -> dict | None:
        """Peak-first open (STORYTELLING 3.7): 2-3 s of the SAME event's payoff, native audio, cut
        before it is explained. Never a different clip, never a calm establishing shot."""
        if not self.cold_open_wanted() or best.duration < 5:
            return None
        s = max(best.start, best.peak - 0.6)
        e = min(best.end, s + 2.6)
        if e - s < 1.8:
            return None
        return {"source_id": best.source_id, "candidate_id": best.id, "start": round(s, 2), "end": round(e, 2)}

    def narration_settings(self) -> dict:
        return {**narration.DEFAULT_SETTINGS, **self.narration}

    def _clip_context(self, it, index: int, total: int) -> dict:
        c = self.candidates.get(it.candidate_id)
        j = (c.judge if c else {}) or {}
        src = self.sources[it.source_id]
        from .gates import numbers
        said = " ".join(w.text for w in src.words if it.start <= w.start < it.end)
        shown = " ".join(t for (tt, t, _, _) in src.ocr if it.start <= tt < it.end)
        rank = (total - index) if self.recipe["archetype"] == "ranked_list" else None
        return {"id": it.id, "label": it.label or j.get("label", ""), "rank": rank,
                "observation": (j.get("happening") or {}).get("observation", ""),
                "before": (j.get("happening") or {}).get("before", ""), "after": (j.get("happening") or {}).get("after", ""),
                "product": j.get("product"), "lesson": j.get("lesson"), "judge_reason": j.get("reason", ""),
                "transcript": (c.transcript if c else "")[:600], "action_at": c.peak if c else None,
                "allowed_numbers": sorted(numbers(said) | numbers(shown))}

    def write_scripts(self, llm: judge.LLM | None = None, regenerate: bool = False) -> None:
        """Decide what is said on every clip.

        Lines are written once. An existing line is kept on later renders (no surprise rewording,
        no repeated model cost) unless `regenerate` is set; a line the person wrote is never
        replaced. Changing the narration amount clears machine-written lines so they are rewritten.
        """
        st = self.narration_settings()
        mode = narration.mode_for(self.recipe, st)
        wps = narration.wps_for(self.recipe, st)
        style = narration.style_for(self.recipe)
        hook_max = self.recipe["script"].get("hook_max_seconds", 3.0)
        for tl in self.timelines:
            n = len(tl.items)
            ctxs = [self._clip_context(it, i, n) for i, it in enumerate(tl.items)]
            if mode == "none":
                for it in tl.items:
                    if it.narration_by != "user":
                        it.narration, it.narration_audio = "", None
                continue
            for it, cx in zip(tl.items, ctxs):
                cx["seconds"] = round(narration.window_for(mode, it.start, it.end, cx["action_at"], hook_max), 1)
                cx["word_budget"] = narration.word_budget(cx["seconds"], wps)
            targets = tl.items if mode != "hook_only" else []
            if regenerate:
                for it in targets:
                    if it.narration_by != "user":
                        it.narration = ""
            missing = [it for it in targets if not it.narration]
            lines: dict[str, str] = {}
            if llm is not None and (missing or not tl.hook):
                try:
                    sysmsg, user = narration.narration_prompt(
                        self.recipe, [{k: v for k, v in cx.items() if k != "action_at" and v} for cx in ctxs],
                        self.params, st, mode)
                    out = judge.parse_json(llm.complete("narration", sysmsg, user, max_tokens=2000))
                    tl.hook = tl.hook or str(out.get("hook") or "")
                    lines = {x["id"]: str(x.get("line", "")) for x in out.get("items", []) if isinstance(x, dict)}
                except Exception as e:                                    # EC-NARR-03 bad LLM output
                    self.log.append(f"narration model failed, using plain lines: {e}")
            if not tl.hook:
                tpl = self.recipe["script"].get("hook_template", "")
                try:
                    vals = {"game": "", "topic": "", "sport": "", **self.recipe.get("params", {}),
                            **{k: v for k, v in self.params.items() if v}, "n": n}      # the real clip count
                    tl.hook = " ".join(tpl.format(**vals).split()) if tpl else ""
                except (KeyError, IndexError):
                    tl.hook = ""
            for it, cx in zip(tl.items, ctxs):
                if it.narration_by == "user":
                    continue
                if it not in targets:
                    it.narration = ""
                    continue
                if it.narration:
                    continue                                              # already written: keep it
                cx["fresh"] = True
                text = lines.get(it.id) or narration.fallback_line(style, cx)
                if not text and mode == "wall_to_wall":
                    it.flags = [f for f in it.flags if f != "needs_script"] + ["needs_script"]   # EC-NARR-07
                it.narration = text
            # the opening line: on the cold open when there is one, else on the first clip
            if tl.items and not tl.cold_open:
                first = tl.items[0]
                if first.narration_by != "user" and tl.hook and (mode == "hook_only" or ctxs[0].get("fresh")
                                                                 or not first.narration):
                    first.narration = tl.hook if mode == "hook_only" or not first.narration \
                        else f"{tl.hook} {first.narration}"
                    if mode != "hook_only":
                        ctxs[0]["word_budget"] += narration.word_budget(min(hook_max, 3.0), wps)
            # lint, prove numbers, fit
            for it, cx in zip(tl.items, ctxs):
                if not it.narration:
                    continue
                it.flags = [f for f in it.flags if not f.startswith(("narration_", "claim_"))]
                if it.narration_by != "user":
                    text, dropped = narration.strip_unproven_numbers(it.narration, set(cx["allowed_numbers"]))
                    if dropped:
                        it.flags.append("claim_removed")                  # EC-NARR-09
                        self.log.append(f"{it.id}: removed unproven number claim: {dropped}")
                        it.narration = text
                budget = cx["word_budget"] if (mode != "hook_only" or it is not tl.items[0]) \
                    else narration.word_budget(hook_max, wps)
                it.narration, trimmed = narration.fit_text(it.narration, max(3, budget))
                if trimmed:
                    it.flags.append("narration_trimmed")
                probs = narration.lint(it.narration, self.recipe["script"])
                if probs:
                    it.flags.append("narration_lint")
                    self.log.append(f"{it.id} narration: {probs}")

    def narrate(self, tts: narration.TTS | None = None, llm: judge.LLM | None = None, keys: dict | None = None) -> None:
        """Write scripts, then voice them with the chosen voice(s) and speed."""
        self.write_scripts(llm)
        st = self.narration_settings()
        mode = narration.mode_for(self.recipe, st)
        wps = narration.wps_for(self.recipe, st)
        speed = float(st.get("speed", 1.0))
        hook_max = self.recipe["script"].get("hook_max_seconds", 3.0)
        duck = st["duck"] if st.get("duck") is not None else self.recipe["voice"].get("duck_gain", 0.25)
        engines: dict[str, narration.TTS] = {}

        def speak(text: str, path: Path, item_voice: str, index: int):
            prov, vid = voices.pick(item_voice, index, st, self.recipe["voice"])
            if tts is not None:
                engine = tts
            else:
                engine = engines.setdefault(prov, narration.get_tts(prov, wps, keys))
            path.parent.mkdir(parents=True, exist_ok=True)
            _, words = engine.synth(text, path, voice=vid, speed=speed)
            return words, vid

        for ti, tl in enumerate(self.timelines):
            tl.cold_open_audio = None
            if tl.cold_open and tl.hook and mode != "none":
                path = self.dir / "voice" / f"{ti}_cold_open.wav"
                words, _ = speak(tl.hook, path, "", 0)
                words, _flags = narration.fit_audio(path, words, tl.cold_open["end"] - tl.cold_open["start"])
                tl.cold_open_audio = str(path)
                self.narration_words[f"cold_open_{ti}"] = words
            for i, it in enumerate(tl.items):
                if not it.narration:
                    it.narration_audio = None
                    self.narration_words.pop(it.id, None)
                    continue
                c = self.candidates.get(it.candidate_id)
                window = narration.window_for(mode if mode != "none" else "wall_to_wall", it.start, it.end,
                                              c.peak if c else None, hook_max,
                                              is_hook=(mode == "hook_only"))
                if i == 0 and not tl.cold_open and mode == "between_items":
                    window = min(it.duration - 0.3, window + hook_max)
                path = self.dir / "voice" / f"{ti}_{it.id}.wav"
                try:
                    words, vid = speak(it.narration, path, it.voice, i)
                except Exception as e:                                    # EC-VOICE-02 a voice provider failed
                    self.log.append(f"{it.id}: voice failed ({type(e).__name__}: {str(e)[:120]})")
                    it.flags.append("voice_failed")
                    it.narration_audio = None
                    continue
                words, flags = narration.fit_audio(path, words, window)
                it.flags = [f for f in it.flags if f not in ("narration_sped_up", "narration_overruns", "voice_failed")] + flags
                it.narration_audio = str(path)
                self.narration_words[it.id] = words
                if mode == "wall_to_wall":
                    it.native_gain = min(it.native_gain, duck)

    def render(self, opts: RenderOpts | None = None) -> list[dict]:
        opts = opts or RenderOpts(aspect=self.recipe["aspect"], framing=self.recipe.get("framing", "auto"),
                                  duck_gain=self.recipe["voice"].get("duck_gain", 0.25))
        self.renders = []
        for i, tl in enumerate(self.timelines):
            out = self.dir / "renders" / f"video_{i + 1:02d}_v{tl.version}.mp4"
            out.parent.mkdir(exist_ok=True)
            nw = {**self.narration_words, "cold_open": self.narration_words.get(f"cold_open_{i}", [])}
            rep = render_timeline(tl, self.sources, out, opts, self.recipe["captions"], nw)
            rep["timeline_version"] = tl.version
            self.renders.append(rep)
        self.save()
        return self.renders
