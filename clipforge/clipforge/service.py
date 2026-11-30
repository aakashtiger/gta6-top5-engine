"""Studio: the one API every front end calls (MCP server, web UI, CLI).

Keeps front ends dumb. All validation, persistence and gating lives here, so a
user driving from Claude/ChatGPT gets exactly the same guarantees as the UI.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

import shutil
import threading
import time
import traceback
from datetime import datetime, timezone

from . import (connections, discover, ingest, judge, learn, ledger, metadata, narration, platforms, publish,
               publishers, timeline, voices)
from .models import PerformanceRecord, RightsBasis, Source, Platform, to_dict
from .pipeline import Project
from .recipes import load_catalog, tree


class StudioError(ValueError):
    pass


@dataclass
class Studio:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("CLIPFORGE_DATA", "./data")))
    llm: judge.LLM | None = None              # server-side judge; None = external/heuristic
    tts_cfg: dict | None = None               # override voice provider (tests use {"provider": "tone"})
    publishers: dict = field(default_factory=dict)
    searchers: dict | None = None             # inject research adapters (tests, custom sources)

    def __post_init__(self):
        self.data_dir = Path(self.data_dir)
        self.overlay_dir = self.data_dir / "learned"
        self.catalog = load_catalog(overlay_dir=self.overlay_dir)
        self._open: dict[str, Project] = {}
        self.rejections = ledger.Rejections(self.data_dir / "ledger" / "rejections.json")
        self.failures = ledger.Failures(self.data_dir / "ledger" / "failures.jsonl")
        self.connections = connections.Store(self.data_dir / "secrets" / "connections.json")
        self.queue = publishers.Queue(self.data_dir / "publish-queue.json")
        self.jobs: dict[str, dict] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------ projects
    def project(self, pid: str) -> Project:
        if pid in self._open:
            return self._open[pid]
        path = self.data_dir / "projects" / pid / "project.json"
        if not path.exists():
            raise StudioError(f"unknown project {pid}")
        p = Project.load(path, self.catalog)
        p.rejected = self.rejections
        self._open[pid] = p
        return p

    def list_projects(self) -> list[dict]:
        out = []
        for f in sorted((self.data_dir / "projects").glob("*/project.json"), key=lambda x: x.stat().st_mtime,
                        reverse=True):
            d = json.loads(f.read_text())
            out.append({"project_id": d["id"], "format": d["recipe_id"], "videos": d["videos"],
                        "sources": len(d["sources"]), "built": len(d["timelines"]),
                        "rendered": len(d["renders"]), "auto_publish": d["auto_publish"]})
        return out

    def summary(self, pid: str) -> dict:
        p = self.project(pid)
        # the step the user is on now (UI step bar highlights it)
        stage = ("publish" if p.renders else "timeline" if p.candidates else
                 "moments" if p.sources else "sources")
        return {"project_id": pid, "format": p.recipe["id"], "label": p.recipe.get("label"),
                "archetype": p.recipe["archetype"], "aspect": p.recipe["aspect"], "videos": p.videos, "params": p.params,
                "auto_publish": p.auto_publish, "stage": stage,
                "sources": [{"source_id": s.id, "title": s.title, "platform": s.platform.value,
                             "rights": s.rights.value, "duration": s.duration} for s in p.sources.values()],
                "candidates": len(p.candidates), "built": len(p.timelines),
                "renders": [{"index": i, "file": Path(r["path"]).name, "duration": round(r["duration"], 1),
                             "failed": len(r["failed"]), "stale": r.get("timeline_version") != p.timelines[i].version
                             if i < len(p.timelines) else True} for i, r in enumerate(p.renders)],
                "log": p.log[-8:]}

    def thumb(self, pid: str, candidate_id: str) -> Path | None:
        """3-frame strip for a timeline block or an alternative."""
        from . import media
        p = self.project(pid)
        c = p.candidates.get(candidate_id)
        if not c:
            raise StudioError("unknown candidate")
        out = p.dir / "thumbs" / f"{c.id}_{c.start:.1f}_{c.end:.1f}.jpg"
        if out.exists():
            return out
        s = p.sources[c.source_id]
        return media.contact_sheet(s.local_path, c.start, c.end, out, n=3)

    def formats(self) -> dict:
        return tree(self.catalog)

    def create_project(self, recipe_id: str, videos: int = 1, params: dict | None = None,
                       auto_publish: bool = False) -> dict:
        if recipe_id not in self.catalog:
            raise StudioError(f"unknown format {recipe_id}; call list_formats")
        if not 1 <= videos <= 50:
            raise StudioError("videos must be 1..50")                         # EC-API-01
        p = Project(self.catalog[recipe_id], self.data_dir / "projects", params=params or {},
                    videos=videos, auto_publish=auto_publish)
        p.rejected = self.rejections
        self._open[p.id] = p
        p.save()
        return {"project_id": p.id, "format": recipe_id, "videos": videos}

    # ------------------------------------------------------------ sources
    def add_sources(self, pid: str, urls: list[str], rights: str = "unknown", download: bool = True,
                    cookies: str | None = None, channel_take: int = 3) -> dict:
        """Add videos, live streams, or channels. A channel link adds its latest `channel_take`
        videos and returns the rest as leads."""
        p = self.project(pid)
        try:
            basis = RightsBasis(rights)
        except ValueError as e:
            raise StudioError(f"rights must be one of {[r.value for r in RightsBasis]}") from e
        added, failed, more = [], [], []
        queue = list(urls)
        seen = {ledger.canonical(s.url) for s in p.sources.values()}
        while queue:
            url = queue.pop(0)
            try:
                if ledger.canonical(url) in seen:
                    continue                                                   # EC-SRC-12 already in project
                plat = ingest.detect_platform(url)
                if plat == Platform.LOCAL:
                    src = Source(url=url, platform=plat, local_path=url, title=Path(url).stem)
                else:
                    try:
                        src = ingest.fetch_info(url, cookies)
                    except ingest.IngestError as e:
                        if "playlist/channel" not in str(e):
                            raise
                        leads = [l for l in discover.expand_channel(url, n=15) if not discover.screen(l, p.recipe)]
                        queue = [l.url for l in leads[:channel_take]] + queue  # EC-SRC-05 channel link
                        more += [{"url": l.url, "title": l.title, "views": l.views} for l in leads[channel_take:]]
                        continue
                    if src.kind.value == "live":
                        src.rights = basis
                        src.meta["live"] = True                               # recorded by start_live, not downloaded
                        p.add_source(src)
                        added.append({"source_id": src.id, "title": src.title, "platform": src.platform.value,
                                      "kind": "live", "note": "live stream: call start_live to clip it as it runs"})
                        continue
                    if download:
                        ingest.download(src, p.dir / "media", cookies=cookies)
                        ingest.fetch_chat(src, p.dir / "media")
                src.rights = basis
                if src.local_path:
                    src.meta["sha256"] = ledger.sha256(src.local_path)        # rejection memory by file hash
                    if not src.duration:
                        from . import media as _m
                        src.duration = _m.probe(src.local_path)["duration"]
                if download:
                    rep = ingest.enrich(src, p.dir / "media", cookies)        # captions, chapters, comments
                else:
                    rep = {}
                seen.add(ledger.canonical(url))
                p.add_source(src)
                added.append({"source_id": src.id, "title": src.title, "platform": src.platform.value,
                              "kind": src.kind.value, "duration": src.duration,
                              "evidence": {k: rep.get(k) for k in ("transcript", "chapters", "comment_marks")}})
            except Exception as e:                                             # EC-SRC-03 one bad link
                failed.append({"url": url, "error": str(e)[:300]})
        p.save()
        return {"added": added, "failed": failed, "more_from_channels": more}

    def source_matrix(self) -> list[dict]:
        return platforms.matrix()

    def research(self, pid: str, max_leads: int = 20, searchers: dict | None = None) -> dict:
        """Look for sources on every platform this format uses; report what each method did."""
        p = self.project(pid)
        res = discover.run(p.recipe, p.params, self.connections.all(), max_leads, searchers or self.searchers)
        known = {ledger.canonical(s.url) for s in p.sources.values()}
        leads = [l for l in res["leads"] if ledger.canonical(l.url) not in known
                 and not self.rejections.find(l.url)]
        out = {"leads": [{"url": l.url, "platform": l.platform, "title": l.title, "creator": l.creator,
                          "views": l.views, "age_hours": round(l.age_hours, 1) if l.age_hours is not None else None,
                          "kind": l.kind, "outlier": round(l.outlier, 3)} for l in leads],
               "coverage": res["coverage"], "screened_out": res["screened_out"],
               "needs_setup": sorted({c["needs"] for c in res["coverage"] if c["status"] == "needs_setup"}),
               "links_only": sorted({c["platform"] for c in res["coverage"] if c["status"] == "links_only"})}
        p.research_log.append({"at": time.time(), "coverage": res["coverage"], "found": len(leads)})
        p.save()
        return out

    # ------------------------------------------------------------ analysis
    def analyse(self, pid: str) -> dict:
        p = self.project(pid)
        out = {}
        for src in p.sources.values():
            if not src.local_path:
                out[src.id] = "not downloaded"
                continue
            if any(c.source_id == src.id for c in p.candidates.values()):
                continue                                                       # EC-API-02 idempotent
            out[src.id] = len(p.analyse(src))
        p.save()
        return {"candidates_per_source": out, "total": len(p.candidates)}

    def judge_packets(self, pid: str) -> list[dict]:
        """For the 'external' judge: the user's own chat model scores these."""
        p = self.project(pid)
        from . import media
        out = []
        for c in p.shortlist():
            s = p.sources[c.source_id]
            pkt = judge.build_packet(c, p.recipe, s.title, s.creator)
            sheet = media.contact_sheet(s.local_path, c.start, c.end, p.dir / "sheets" / f"{c.id}.jpg")
            pkt["contact_sheet"] = str(sheet) if sheet else None
            out.append(pkt)
        return out

    def submit_judgements(self, pid: str, verdicts: dict[str, dict]) -> dict:
        p = self.project(pid)
        smax = max((c.score for c in p.candidates.values()), default=1.0) or 1.0
        ok, bad = [], []
        for cid, raw in verdicts.items():
            c = p.candidates.get(cid)
            if not c:
                bad.append({"id": cid, "error": "unknown candidate"})
                continue
            try:
                v = judge.parse_verdict(json.dumps(raw) if isinstance(raw, dict) else str(raw),
                                        judge.judge_mode(p.recipe))
                judge.apply_verdict(c, v, p.sources[c.source_id].duration, smax)
                ok.append(cid)
            except Exception as e:
                bad.append({"id": cid, "error": str(e)})
        p.save()
        return {"accepted": ok, "rejected": bad}

    def judge_server(self, pid: str) -> dict:
        p = self.project(pid)
        cands = p.judge(self.llm)
        p.save()
        return {"judged": len(cands), "keep": sum(1 for c in cands if "judge_reject" not in c.flags)}

    # ------------------------------------------------------------ timelines
    def watch_packets(self, pid: str, budget_per_source: int | None = None) -> list[dict]:
        return self.project(pid).watch_packets(budget_per_source)

    def submit_observations(self, pid: str, source_id: str, sheet: dict, observations: dict | list) -> dict:
        p = self.project(pid)
        if source_id not in p.sources:
            raise StudioError("unknown source")
        new = p.add_observations(source_id, sheet, observations)
        p.save()
        return {"new_events": [{"candidate_id": c.id, "start": c.start, "end": c.end,
                                "event_key": c.judge.get("event_key")} for c in new]}

    def watch_server(self, pid: str, budget_per_source: int | None = None) -> dict:
        p = self.project(pid)
        if self.llm is None:
            raise StudioError("no vision model configured; use get_watch_sheets from your assistant")
        n = p.watch(self.llm, budget_per_source)
        p.save()
        return {"new_events": n}

    def reject(self, pid: str, index: int, item_id: str, reason: str) -> dict:
        """Permanent: this event never comes back, in this project or any other (EC-LEDGER-03)."""
        p = self.project(pid)
        tl = p.timelines[index]
        it = next((i for i in tl.items if i.id == item_id), None)
        if not it:
            raise StudioError(f"no item {item_id}")
        c, src = p.candidates.get(it.candidate_id), p.sources[it.source_id]
        self.rejections.add(src.url, reason, (c.judge.get("event_key", "") if c else ""),
                            src.meta.get("sha256", ""), (it.start, it.end))
        alts = [a for a in self.alternatives(pid, index, 20)
                if not p.is_rejected(p.candidates[a["candidate_id"]])]
        if alts:
            timeline.replace(tl, item_id, p.candidates[alts[0]["candidate_id"]])
            action = "replaced"
        elif len(tl.items) - 1 >= p.recipe["items"]["min"]:
            timeline.remove(tl, item_id, p.recipe)
            action = "removed"
        else:
            action = "kept in timeline until you add sources: no replacement and the format's minimum would break"
        if p.recipe["archetype"] == "ranked_list":
            timeline.relabel_ranks(tl)
        p.save()
        return {"rejected": True, "timeline": action, "view": self.timeline_view(pid, index)}

    def build(self, pid: str) -> dict:
        p = self.project(pid)
        if any(m == "enforce" for m in p.gate_modes().values()):
            q = p.qualify(p.shortlist())                   # frame gates on finalists only (SOP 4.4)
            p.log.append(f"qualify: {q['checked']} checked, {q['failed']} failed a gate")
        tls = p.build_timelines()
        p.save()
        out = {"videos": [self.timeline_view(pid, i) for i in range(len(tls))], "log": p.log[-5:]}
        if not tls:                                                             # EC-SEL-05
            rejected = sum(1 for c in p.candidates.values() if "judge_reject" in c.flags)
            out["warning"] = (f"no video could be built: {len(p.candidates)} candidates, {rejected} rejected "
                              f"by the judge, need >= {p.recipe['items']['min']} distinct moments. "
                              "Add more sources or re-judge.")
        return out

    def timeline_view(self, pid: str, index: int = 0) -> dict:
        p = self.project(pid)
        if not 0 <= index < len(p.timelines):
            raise StudioError(f"video index {index} out of range ({len(p.timelines)} built)")
        tl = p.timelines[index]
        return {"index": index, "version": tl.version, "hook": tl.hook, "duration": round(tl.duration, 1),
                "title": tl.title, "description": tl.description, "hashtags": tl.hashtags,
                "cold_open": tl.cold_open,
                "items": [{"item_id": it.id, "candidate_id": it.candidate_id, "label": it.label,
                           "score": round(p.candidates[it.candidate_id].judge.get("score",
                                          p.candidates[it.candidate_id].score * 10), 1)
                           if it.candidate_id in p.candidates else 0, "source": p.sources[it.source_id].title,
                           "start": it.start, "end": it.end, "seconds": round(it.duration, 1),
                           "narration": it.narration, "native_gain": it.native_gain, "locked": it.locked,
                           "voice": it.voice, "written_by": it.narration_by or "auto", "flags": it.flags,
                           "transcript": p.candidates[it.candidate_id].transcript[:240]
                           if it.candidate_id in p.candidates else "",
                           "judge": p.candidates[it.candidate_id].judge.get("reason", "")
                           if it.candidate_id in p.candidates else "",
                           "happening": (p.candidates[it.candidate_id].judge.get("happening") or {}).get("observation", "")
                           if it.candidate_id in p.candidates else "",
                           "gates": p.candidates[it.candidate_id].judge.get("gates", {})
                           if it.candidate_id in p.candidates else {}} for it in tl.items]}

    def alternatives(self, pid: str, index: int, n: int = 5) -> list[dict]:
        """Unused candidates, best first: what 'replace this clip' can swap in."""
        p = self.project(pid)
        used = {it.candidate_id for tl in p.timelines for it in tl.items}
        free = sorted((c for c in p.candidates.values() if c.id not in used and "judge_reject" not in c.flags),
                      key=lambda c: c.score, reverse=True)[:n]
        return [{"candidate_id": c.id, "source": p.sources[c.source_id].title, "start": c.start, "end": c.end,
                 "score": c.score, "transcript": c.transcript[:200]} for c in free]

    def edit(self, pid: str, index: int, op: str, args: dict) -> dict:
        p = self.project(pid)
        tl = p.timelines[index]
        a = args or {}
        if op not in timeline.OPS:
            raise StudioError(f"op must be one of {sorted(timeline.OPS)}")
        if op == "remove":
            timeline.remove(tl, a["item_id"], p.recipe)
        elif op == "move":
            timeline.move(tl, a["item_id"], int(a["to_index"]))
        elif op == "replace":
            cand = p.candidates.get(a["candidate_id"])
            if not cand:
                raise StudioError("unknown candidate; call alternatives first")
            timeline.replace(tl, a["item_id"], cand)
        elif op == "trim":
            peak = p.candidates[tl.items[[i.id for i in tl.items].index(a["item_id"])].candidate_id].peak
            timeline.trim(tl, a["item_id"], p.sources, p.recipe, float(a.get("start_delta", 0)),
                          float(a.get("end_delta", 0)), peak)
        elif op in ("narration", "hook"):
            timeline.set_narration(tl, a.get("item_id") if op == "narration" else None, a["text"])
        elif op == "audio":
            timeline.set_audio(tl, a["item_id"], float(a["native_gain"]))
        elif op == "lock":
            timeline.lock(tl, a["item_id"], bool(a.get("locked", True)))
        elif op == "voice":
            timeline.set_voice(tl, a["item_id"], str(a.get("voice", "")))
        if p.recipe["archetype"] == "ranked_list" and op in ("remove", "move", "replace"):
            timeline.relabel_ranks(tl)
        p.save()
        return self.timeline_view(pid, index)

    # ------------------------------------------------------------ narration and voices
    def narration_settings(self, pid: str, changes: dict | None = None) -> dict:
        """Read or change how much narration there is, how fast, in what tone, and in which voice(s)."""
        p = self.project(pid)
        if changes:
            try:
                clean = narration.validate_settings(changes)
            except narration.SettingsError as e:
                raise StudioError(str(e)) from e
            before = narration.mode_for(p.recipe, p.narration_settings())
            p.narration.update(clean)
            after = narration.mode_for(p.recipe, p.narration_settings())
            for tl in p.timelines:                       # audio is stale; machine-written lines are rewritten
                for it in tl.items:
                    it.narration_audio = None
                    if before != after and it.narration_by != "user":
                        it.narration = ""
                if "cold_open" in clean and tl.items:
                    best = max((p.candidates[i.candidate_id] for i in tl.items if i.candidate_id in p.candidates),
                               key=lambda c: c.score, default=None)
                    tl.cold_open = p._cold_open(best) if best else None
                tl.version += 1
            p.save()
        st = p.narration_settings()
        mode = narration.mode_for(p.recipe, st)
        out = {"settings": st, "effective_amount": {v: k for k, v in narration.AMOUNTS.items()}[mode],
               "format_default": {v: k for k, v in narration.AMOUNTS.items()}[p.recipe["narration"]],
               "script_style": narration.style_for(p.recipe),
               "words_per_second": round(narration.wps_for(p.recipe, st), 2),
               "cold_open": p.cold_open_wanted()}
        if mode == "none" and any(s.rights.value == "transformative" for s in p.sources.values()):
            out["warning"] = ("Narration is off, but some footage is marked as used with commentary. "
                              "Publishing those clips will be blocked.")           # EC-RIGHTS-02
        return out

    def voices(self, language: str | None = None) -> list[dict]:
        return voices.catalog(self.connections.connected_names(), language)

    def preview_script(self, pid: str, regenerate: bool = False) -> dict:
        """Write the scripts without voicing or rendering, so they can be read first.
        regenerate=True rewrites machine-written lines (never the person's own)."""
        p = self.project(pid)
        if not p.timelines:
            raise StudioError("build first")
        p.write_scripts(self.llm, regenerate)
        for tl in p.timelines:
            tl.version += 1
        p.save()
        return {"videos": [self.timeline_view(pid, i) for i in range(len(p.timelines))]}

    # ------------------------------------------------------------ produce
    def _tts(self, p: Project):
        cfg = self.tts_cfg or {}
        if cfg.get("provider") == "tone":
            return narration.ToneTTS(narration.wps_for(p.recipe, p.narration_settings()))
        return None                                       # per-voice engines chosen in Project.narrate

    def fetch_full_quality(self, pid: str, fetcher=None) -> dict:
        """Fetch only the stretches that made the cut, at up to 1080p (SOP 4.4)."""
        p = self.project(pid)
        fetcher = fetcher or ingest.fetch_section
        got, failed = 0, []
        for tl in p.timelines:
            spans = [(it.source_id, it.start, it.end) for it in tl.items]
            if tl.cold_open:
                spans.append((tl.cold_open["source_id"], tl.cold_open["start"], tl.cold_open["end"]))
            for sid, a, b in spans:
                src = p.sources[sid]
                if src.platform == Platform.LOCAL or not src.url.startswith("http"):
                    continue
                if any(h["start"] <= a and h["end"] >= b and Path(h["path"]).exists() for h in src.meta.get("hq", [])):
                    continue
                try:
                    src.meta.setdefault("hq", []).append(fetcher(src, a, b, p.dir / "media"))
                    got += 1
                except Exception as e:                                         # EC-HQ-01 falls back to the analysis copy
                    failed.append({"source": src.title, "error": str(e)[:160]})
        p.save()
        return {"fetched": got, "failed": failed}

    def render(self, pid: str, opts=None, full_quality: bool = True) -> list[dict]:
        p = self.project(pid)
        if not p.timelines:
            raise StudioError("build first")
        hq = self.fetch_full_quality(pid) if full_quality else {"failed": []}
        p.narrate(self._tts(p), self.llm, self.connections.all())
        reps = p.render(opts)
        for rep, tl in zip(reps, p.timelines):
            rep["warnings"] = [f"{it.label or it.id}: {f}" for it in tl.items for f in it.flags]
            if hq["failed"]:
                rep["warnings"].append(f"{len(hq['failed'])} clip(s) rendered from the lower-quality analysis copy")
        self.write_metadata(pid)
        p.save()
        return reps

    def write_metadata(self, pid: str, overwrite: bool = False) -> list[dict]:
        """Title, description and hashtags per video, with source credits."""
        p = self.project(pid)
        out = []
        for i, tl in enumerate(p.timelines):
            if tl.title and not overwrite:
                out.append({"title": tl.title, "description": tl.description, "hashtags": tl.hashtags})
                continue
            view = self.timeline_view(pid, i)
            srcs = [{"creator": p.sources[it.source_id].creator, "rights": p.sources[it.source_id].rights.value}
                    for it in tl.items]
            m = metadata.build(p.recipe, p.params, view["items"], tl.hook, srcs, self.llm)
            tl.title, tl.description, tl.hashtags = m["title"], m["description"], m["hashtags"]
            out.append(m)
        p.save()
        return out

    def set_metadata(self, pid: str, index: int, title: str | None = None, description: str | None = None,
                     hashtags: list[str] | None = None) -> dict:
        p = self.project(pid)
        tl = p.timelines[index]
        if title is not None:
            probs = metadata.lint_title(title)
            if probs and "empty title" in probs:
                raise StudioError("a title is required")
            tl.title = title.strip()[:100]
        if description is not None:
            tl.description = description
        if hashtags is not None:
            tl.hashtags = [h.lstrip("#") for h in hashtags if h.strip()]
        p.save()
        return {"title": tl.title, "description": tl.description, "hashtags": tl.hashtags,
                "problems": metadata.lint_title(tl.title)}

    def publish(self, pid: str, platforms: list[str], schedule: bool = True,
                metadata: dict | None = None, dry_run: bool = False) -> dict:
        """Upload, schedule, queue or prepare an upload kit, per platform, with receipts."""
        p = self.project(pid)
        if not p.renders:
            raise StudioError("render first")
        stale = [r["path"] for r, tl in zip(p.renders, p.timelines) if r.get("timeline_version") != tl.version]
        if stale:                                                               # EC-TL-05
            raise StudioError("the timeline changed after rendering; render again before publishing")
        blocked = {}
        for i, tl in enumerate(p.timelines):
            probs = publish.rights_gate(tl, p.sources, p.recipe, narration.mode_for(p.recipe, p.narration_settings()))
            if probs:
                blocked[i] = probs
        plan = publish.plan_schedule(len(p.renders), platforms) if schedule else \
            [{"index": i, "at": None, "platforms": platforms} for i in range(len(p.renders))]
        results = []
        for slot, rep, tl in zip(plan, p.renders, p.timelines):
            i = slot["index"]
            if i in blocked:
                results.append({"video": i, "blocked": blocked[i]})
                continue
            meta = (metadata or {}).get(str(i), {})
            spec = publish.PostSpec(rep["path"], meta.get("title") or tl.title or tl.hook or "New video",
                                    meta.get("description", tl.description), tl.hashtags, slot["at"],
                                    aspect=p.recipe["aspect"])
            for plat in platforms:
                key = f"{pid}:{i}:{plat}"
                if any(r.get("key") == key and r.get("id") for r in p.published):
                    results.append({"video": i, "platform": plat, "skipped": "already published"})   # EC-PUB-07
                    continue
                try:
                    pub = self.publishers.get(plat) or (publish.DryRunPublisher(plat) if dry_run else
                                                        publishers.make(plat, self.connections, p.dir / "upload_kits",
                                                                        p.recipe["category"]))
                    probs = pub.validate(spec)
                    if probs:
                        raise publish.PublishError("; ".join(probs))
                    if slot["at"] and getattr(pub, "native_scheduling", True) is False:
                        row = self.queue.add(plat, spec, pid, i)                       # EC-PUB-09
                        receipt = {"platform": plat, "queued": True, "scheduled": row["due"],
                                   "note": "the app posts this when due; keep it running"}
                    else:
                        receipt = pub.upload(spec)
                    receipt = {"video": i, "key": key, "at": time.time(), **receipt}
                    p.published.append(receipt)
                    results.append(receipt)
                except Exception as e:
                    self.failures.log("publish", str(e), key=key)
                    results.append({"video": i, "platform": plat, "error": str(e)[:300]})
        p.log.append(f"publish: {len(results)} results")
        p.save()
        return {"results": results, "blocked": blocked}

    def publish_due(self, now: datetime | None = None) -> list[dict]:
        """Post queued videos whose time has come. Call on a timer while the app runs."""
        out = []
        for row in self.queue.due(now):
            if row["attempts"] >= 3:
                self.queue.mark(row["key"], "failed", error="gave up after 3 attempts")   # EC-PUB-10
                continue
            try:
                p = self.project(row["project_id"])
                pub = self.publishers.get(row["platform"]) or publishers.make(row["platform"], self.connections,
                                                                              p.dir / "upload_kits", p.recipe["category"])
                spec = publish.PostSpec(**{**row["spec"], "publish_at": None})
                receipt = {"video": row["video"], "key": row["key"], "at": time.time(), **pub.upload(spec)}
                p.published = [r for r in p.published if not (r.get("key") == row["key"] and r.get("queued"))] + [receipt]
                p.save()
                self.queue.mark(row["key"], "published", id=receipt.get("id"))
                out.append(receipt)
            except Exception as e:
                self.queue.mark(row["key"], "queued", error=str(e)[:200])
                out.append({"key": row["key"], "error": str(e)[:200]})
        return out

    def fetch_performance(self, pid: str) -> dict:
        """Pull metrics for this project's published videos from each connected platform."""
        p = self.project(pid)
        got, gaps = [], []
        for r in p.published:
            if not r.get("id") or r.get("manual"):
                continue
            plat = r["platform"]
            try:
                pub = self.publishers.get(plat) or publishers.make(plat, self.connections, p.dir / "upload_kits",
                                                                   p.recipe["category"])
                if not hasattr(pub, "metrics"):
                    gaps.append({"platform": plat, "why": "no metrics for this platform yet"})
                    continue
                m = pub.metrics(r["id"], datetime.fromtimestamp(r["at"], timezone.utc))
            except Exception as e:                                              # EC-PERF-01
                gaps.append({"platform": plat, "video": r["video"], "why": str(e)[:200]})
                continue
            tl = p.timelines[r["video"]] if r["video"] < len(p.timelines) else None
            dur = tl.duration if tl else 0
            feats = {"items": [{"duration": it.duration, "breakdown": p.candidates[it.candidate_id].breakdown,
                                "moment_type": p.candidates[it.candidate_id].moment_type}
                               for it in (tl.items if tl else []) if it.candidate_id in p.candidates],
                     "narration": p.narration_settings()["amount"], "cold_open": bool(tl and tl.cold_open)}
            avg = m.get("avg_view_seconds") or (m.get("avg_view_pct", 0) / 100 * dur if m.get("avg_view_pct") else 0)
            rec = {"project_id": pid, "platform": plat, "video_id": r["id"], "recipe_id": p.recipe["id"],
                   "views": int(m.get("views", 0) or 0), "likes": int(m.get("likes", 0) or 0),
                   "comments": int(m.get("comments", 0) or 0), "shares": int(m.get("shares", 0) or 0),
                   "avg_view_seconds": float(avg or 0), "duration": float(dur), "retention": m.get("retention", []),
                   "hours_since_publish": (time.time() - r["at"]) / 3600, "features": feats}
            got.append(rec)
            if m.get("analytics_gap"):
                gaps.append({"platform": plat, "video": r["video"], "why": m["analytics_gap"]})
        if got:
            self._store_performance(got)
        return {"updated": len(got), "gaps": gaps}

    def automate(self, pid: str, platforms: list[str] | None = None, find_sources: bool = True,
                 max_sources: int = 6, progress=None) -> dict:
        """Hands-off run: research, fetch, analyse, watch, judge, build, render, and publish if allowed."""
        p = self.project(pid)
        say = progress or (lambda *_: None)
        out: dict = {}
        if find_sources and not any(s.local_path for s in p.sources.values()):
            say("Looking for sources", 0.05)
            res = self.research(pid, max_leads=max_sources * 3)
            out["research"] = {"found": len(res["leads"]), "needs_setup": res["needs_setup"]}
            if res["leads"]:
                rights = "transformative" if narration.mode_for(p.recipe, p.narration_settings()) in (
                    "between_items", "wall_to_wall") else "unknown"
                self.add_sources(pid, [l["url"] for l in res["leads"][:max_sources]], rights=rights)
        if not any(s.local_path for s in p.sources.values()):
            out["stopped"] = "no sources: paste links or connect a platform for research"
            return out
        say("Finding moments", 0.25)
        self.analyse(pid)
        if self.llm is not None:
            say("Watching the footage", 0.4)
            out["watch"] = self.watch_server(pid, budget_per_source=20)
            say("Judging clips", 0.55)
            self.judge_server(pid)
        say("Building timelines", 0.65)
        built = self.build(pid)
        if not built["videos"]:
            out["stopped"] = built.get("warning", "no video could be built")
            return out
        say("Rendering", 0.75)
        out["renders"] = self.render(pid)
        if p.auto_publish and platforms:
            say("Publishing", 0.95)
            out["publish"] = self.publish(pid, platforms)
        say("Done", 1.0)
        return out

    # ------------------------------------------------------------ live
    def start_live(self, pid: str, source_id: str | None = None, record: bool = True) -> dict:
        """Start recording a live source into a rolling buffer. Call live_tick on a timer."""
        from .live import LiveSession
        p = self.project(pid)
        src = p.sources.get(source_id) if source_id else next((s for s in p.sources.values() if s.meta.get("live")), None)
        if not src:
            raise StudioError("add a live stream link first")
        cfg = p.recipe.get("live", {})
        seg = float(cfg.get("segment_seconds", 30))
        rec = None
        if record:
            rec = ingest.LiveRecorder(src.url, p.dir / "live" / "segments", int(seg))
            rec.start()
        sess = LiveSession(p, p.dir / "live", title=src.title, creator=src.creator, rights=src.rights, segment_s=seg,
                           buffer_s=float(cfg.get("buffer_seconds", 300)), cooldown=float(cfg.get("cooldown_seconds", 90)))
        self._live = getattr(self, "_live", {})
        self._live[pid] = {"session": sess, "recorder": rec}
        return {"recording": bool(rec), "segment_seconds": seg, "buffer_seconds": sess.buffer_s}

    def live_tick(self, pid: str, segments: list | None = None) -> dict:
        live = getattr(self, "_live", {}).get(pid)
        if not live:
            raise StudioError("live clipping is not running for this project")
        segs = segments if segments is not None else live["recorder"].segments()
        clips = live["session"].tick([Path(x) for x in segs])
        p = self.project(pid)
        p.save()
        return {"new_clips": clips, "total_clips": len(live["session"].clips)}

    def stop_live(self, pid: str) -> dict:
        live = getattr(self, "_live", {}).pop(pid, None)
        if live and live["recorder"]:
            live["recorder"].stop()
        return {"stopped": bool(live), "clips": len(live["session"].clips) if live else 0}

    # ------------------------------------------------------------ setup, checks, estimates
    def connection_status(self) -> dict:
        return self.connections.status()

    def connect(self, name: str, fields: dict) -> dict:
        try:
            return self.connections.set(name, fields)
        except connections.ConnectionError_ as e:
            raise StudioError(str(e)) from e

    def test_connection(self, name: str) -> dict:
        return publishers.test_connection(name, self.connections)

    def doctor(self) -> dict:
        """What works on this machine, and what to install for the rest."""
        from . import ocr
        checks = []

        def add(name, ok, fix="", needed="required"):
            checks.append({"name": name, "ok": bool(ok), "needed": needed, **({"fix": fix} if not ok and fix else {})})
        add("ffmpeg", shutil.which("ffmpeg"), "install ffmpeg and add it to PATH")
        add("ffprobe", shutil.which("ffprobe"), "comes with ffmpeg")
        try:
            import yt_dlp
            add("yt-dlp (downloads)", True)
            checks[-1]["version"] = yt_dlp.version.__version__
        except Exception:
            add("yt-dlp (downloads)", False, "pip install -U yt-dlp")
        for mod, label, fix, need in (("faster_whisper", "local transcripts", "pip install faster-whisper",
                                       "recommended: sources without captions get no transcript otherwise"),
                                      ("edge_tts", "free narration voices", "pip install edge-tts", "needed for narration unless another voice provider is set")):
            try:
                __import__(mod)
                add(label, True, needed=need)
            except Exception:
                add(label, False, fix, need)
        add("on-screen text reading", ocr.available(), "pip install rapidocr-onnxruntime",
            "recommended for sports, products and game HUDs")
        add("a vision model for watching and judging", self.llm is not None or True,
            needed="use your assistant over MCP, or add an API key in Connections")
        checks[-1]["ok"] = self.llm is not None
        checks[-1]["note"] = "server-side model configured" if self.llm else "none configured here: your assistant does this over MCP"
        return {"ready": all(c["ok"] for c in checks if c["needed"] == "required"), "checks": checks}

    def estimate(self, pid: str, budget_per_source: int | None = None) -> dict:
        """What a run will cost in model calls, before it starts."""
        p = self.project(pid)
        sheets = sum(len(sh) for _, sh in p.watch_plan(budget_per_source)) if any(
            s.local_path for s in p.sources.values()) else 0
        full = sum(len(sh) for _, sh in p.watch_plan(None)) if sheets else 0
        need = p.recipe["items"].get("default", p.recipe["items"]["max"]) * p.videos
        judge_calls = need * p.recipe["judge"].get("shortlist_factor", 3)
        minutes = sum(float(s.duration or 0) for s in p.sources.values()) / 60
        return {"footage_minutes": round(minutes, 1), "watch_sheets": sheets, "watch_sheets_for_full_coverage": full,
                "coverage": round(sheets / full, 2) if full else 0, "judge_calls": judge_calls,
                "script_calls": p.videos, "image_calls_total": sheets + judge_calls,
                "note": "Each sheet and each judged clip is one image sent to the model. Lower the watch budget to spend less; raise it for calmer footage."}

    # ------------------------------------------------------------ background jobs
    def start_job(self, kind: str, pid: str, fn, *args, **kwargs) -> dict:
        """Run a long step without blocking; poll job(id). One running job per project (EC-JOB-01)."""
        with self._lock:
            for j in self.jobs.values():
                if j["project_id"] == pid and j["state"] == "running":
                    raise StudioError(f"'{j['kind']}' is still running for this project")
            jid = f"job_{len(self.jobs) + 1}_{int(time.time() * 1000) % 100000}"
            job = {"id": jid, "kind": kind, "project_id": pid, "state": "running", "progress": 0.0,
                   "message": "Starting", "started": time.time(), "result": None, "error": None}
            self.jobs[jid] = job

        def progress(msg: str, frac: float):
            job["message"], job["progress"] = msg, round(float(frac), 2)

        def run():
            try:
                import inspect
                kw = dict(kwargs)
                if "progress" in inspect.signature(fn).parameters:
                    kw["progress"] = progress
                job["result"] = fn(*args, **kw)
                job["state"], job["progress"], job["message"] = "done", 1.0, "Done"
            except Exception as e:                                               # EC-JOB-02
                job["state"], job["error"] = "failed", str(e)[:400]
                self.failures.log("job", str(e), key=f"{kind}:{pid}")
                job["trace"] = traceback.format_exc()[-800:]
            job["finished"] = time.time()
        threading.Thread(target=run, daemon=True).start()
        return {"job_id": jid}

    def job(self, jid: str) -> dict:
        j = self.jobs.get(jid)
        if not j:
            raise StudioError("unknown job")
        return {k: v for k, v in j.items() if k != "trace"}

    # ------------------------------------------------------------ learning
    def _store_performance(self, records: list[dict]) -> None:
        """Latest reading per (platform, video) replaces the previous one."""
        path = self.data_dir / "performance.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        keys = {(r["platform"], r["video_id"]) for r in records}
        old = [r for r in self.performance() if (r["platform"], r["video_id"]) not in keys]
        with path.open("w") as f:
            for r in old + [to_dict(PerformanceRecord(**r)) for r in records]:
                f.write(json.dumps(r) + "\n")

    def record_performance(self, records: list[dict]) -> dict:
        self._store_performance(records)
        return {"stored": len(records)}

    def performance(self, recipe_id: str | None = None) -> list[dict]:
        path = self.data_dir / "performance.jsonl"
        if not path.exists():
            return []
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        return [r for r in rows if recipe_id is None or r["recipe_id"] == recipe_id]

    def learn(self, recipe_id: str) -> dict:
        recipe = self.catalog[recipe_id]
        recs = [PerformanceRecord(**r) for r in self.performance(recipe_id)]
        changes = {}
        for name, fn in (("signals", learn.propose_weights), ("length", learn.propose_length)):
            patch = fn(recs, recipe)
            if patch:
                learn.write_overlay(self.overlay_dir, recipe_id, patch)
                changes[name] = {k: v for k, v in patch.items() if not k.startswith("_")}
        if changes:
            self.catalog = load_catalog(overlay_dir=self.overlay_dir)
        return {"recipe": recipe_id, "videos": len(recs), "changes": changes or "not enough data yet"}
