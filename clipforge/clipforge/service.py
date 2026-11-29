"""Studio: the one API every front end calls (MCP server, web UI, CLI).

Keeps front ends dumb. All validation, persistence and gating lives here, so a
user driving from Claude/ChatGPT gets exactly the same guarantees as the UI.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from . import discover, ingest, judge, learn, ledger, narration, publish, timeline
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

    def __post_init__(self):
        self.data_dir = Path(self.data_dir)
        self.overlay_dir = self.data_dir / "learned"
        self.catalog = load_catalog(overlay_dir=self.overlay_dir)
        self._open: dict[str, Project] = {}
        self.rejections = ledger.Rejections(self.data_dir / "ledger" / "rejections.json")
        self.failures = ledger.Failures(self.data_dir / "ledger" / "failures.jsonl")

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
                    cookies: str | None = None) -> dict:
        p = self.project(pid)
        try:
            basis = RightsBasis(rights)
        except ValueError as e:
            raise StudioError(f"rights must be one of {[r.value for r in RightsBasis]}") from e
        added, failed = [], []
        for url in urls:
            try:
                plat = ingest.detect_platform(url)
                if plat == Platform.LOCAL:
                    src = Source(url=url, platform=plat, local_path=url, title=Path(url).stem)
                else:
                    src = ingest.fetch_info(url, cookies)
                    if download:
                        ingest.download(src, p.dir / "media", cookies=cookies)
                        ingest.fetch_chat(src, p.dir / "media")
                src.rights = basis
                if src.local_path:
                    src.meta["sha256"] = ledger.sha256(src.local_path)        # rejection memory by file hash
                p.add_source(src)
                added.append({"source_id": src.id, "title": src.title, "platform": src.platform.value,
                              "kind": src.kind.value, "duration": src.duration})
            except Exception as e:                                             # EC-SRC-03 one bad link
                failed.append({"url": url, "error": str(e)[:300]})
        p.save()
        return {"added": added, "failed": failed}

    def research(self, pid: str, max_leads: int = 20) -> dict:
        p = self.project(pid)
        leads: list[discover.Lead] = []
        errors = []
        for q in discover.expand_queries(p.recipe, p.params):
            try:
                leads += discover.youtube_search(q, n=max_leads)
            except Exception as e:                                             # EC-RES-05 adapter down
                errors.append(f"youtube:{q}: {e}")
        ranked = discover.dedupe_and_rank(leads)[:max_leads]
        return {"leads": [{"url": l.url, "title": l.title, "creator": l.creator, "views": l.views,
                           "outlier": round(l.outlier, 3)} for l in ranked], "errors": errors}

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
                "items": [{"item_id": it.id, "candidate_id": it.candidate_id, "label": it.label,
                           "score": round(p.candidates[it.candidate_id].judge.get("score",
                                          p.candidates[it.candidate_id].score * 10), 1)
                           if it.candidate_id in p.candidates else 0, "source": p.sources[it.source_id].title,
                           "start": it.start, "end": it.end, "seconds": round(it.duration, 1),
                           "narration": it.narration, "native_gain": it.native_gain, "locked": it.locked,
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
        if p.recipe["archetype"] == "ranked_list" and op in ("remove", "move", "replace"):
            timeline.relabel_ranks(tl)
        p.save()
        return self.timeline_view(pid, index)

    # ------------------------------------------------------------ produce
    def render(self, pid: str, opts=None) -> list[dict]:
        p = self.project(pid)
        if not p.timelines:
            raise StudioError("build first")
        tts = narration.get_tts(self.tts_cfg or p.recipe["voice"])
        p.narrate(tts, self.llm)
        return p.render(opts)

    def publish(self, pid: str, platforms: list[str], schedule: bool = True,
                metadata: dict | None = None) -> dict:
        p = self.project(pid)
        if not p.renders:
            raise StudioError("render first")
        blocked = {}
        for i, tl in enumerate(p.timelines):
            probs = publish.rights_gate(tl, p.sources, p.recipe)
            if probs:
                blocked[i] = probs
        stale = [r["path"] for r, tl in zip(p.renders, p.timelines) if r.get("timeline_version") != tl.version]
        if stale:                                                               # EC-TL-05
            raise StudioError(f"timeline edited after render; re-render first: {stale}")
        plan = publish.plan_schedule(len(p.renders), platforms) if schedule else \
            [{"index": i, "at": None, "platforms": platforms} for i in range(len(p.renders))]
        results = []
        for slot, rep, tl in zip(plan, p.renders, p.timelines):
            if slot["index"] in blocked:
                results.append({"video": slot["index"], "blocked": blocked[slot["index"]]})
                continue
            meta = (metadata or {}).get(str(slot["index"]), {})
            spec = publish.PostSpec(rep["path"], meta.get("title") or tl.title or tl.hook or "New video",
                                    meta.get("description", tl.description), tl.hashtags, slot["at"],
                                    aspect=p.recipe["aspect"])
            for plat in platforms:
                pub = self.publishers.get(plat) or publish.DryRunPublisher(plat)
                try:
                    results.append({"video": slot["index"], **pub.upload(spec)})
                except Exception as e:
                    results.append({"video": slot["index"], "platform": plat, "error": str(e)})
        p.log.append(f"publish: {results}")
        p.save()
        return {"results": results, "blocked": blocked}

    def automate(self, pid: str, platforms: list[str] | None = None) -> dict:
        """Full hands-off run for users who chose no review."""
        p = self.project(pid)
        self.analyse(pid)
        if self.llm is not None:
            self.judge_server(pid)
        self.build(pid)
        renders = self.render(pid)
        out = {"renders": renders}
        if p.auto_publish and platforms:
            out["publish"] = self.publish(pid, platforms)
        return out

    # ------------------------------------------------------------ learning
    def record_performance(self, records: list[dict]) -> dict:
        path = self.data_dir / "performance.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            for r in records:
                f.write(json.dumps(to_dict(PerformanceRecord(**r))) + "\n")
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
