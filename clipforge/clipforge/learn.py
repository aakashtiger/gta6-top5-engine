"""Learn from published performance; feed back into recipes as overlays.

Two levels:
  user/channel overlay : per-recipe signal weights + length targets for THIS user
  core proposals       : anonymised deltas aggregated across users; promoted into
                         the shipped recipes only after a guarded review
                         (users never see code; you see aggregate learnings).

Retention is the main teacher. For each item we measure how well it HELD the
audience relative to natural decay, and credit the signals that were high in
that item. Small samples never move weights (EC-LEARN-01), young videos are
excluded (EC-LEARN-02), and every move is bounded (EC-LEARN-03).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from .models import PerformanceRecord

MIN_VIDEOS = 8
MIN_AGE_HOURS = 48
MAX_STEP = 0.25           # max relative change per learning run
W_BOUNDS = (0.05, 3.0)


def item_holds(rec: PerformanceRecord) -> list[tuple[dict, float]]:
    """[(item_signal_breakdown, hold_score)] where hold > 0 means beat the decay trend."""
    items = rec.features.get("items", [])
    ret = np.asarray(rec.retention, dtype=float)
    if ret.size < 10 or not items or rec.duration <= 0:
        return []
    # natural decay: fit log-linear trend to the whole curve
    x = np.linspace(0, 1, ret.size)
    y = np.log(np.clip(ret, 1e-3, None))
    slope, icpt = np.polyfit(x, y, 1)
    out = []
    t = 0.0
    for it in items:
        a, b = t / rec.duration, min(1.0, (t + it["duration"]) / rec.duration)
        t += it["duration"]
        ia, ib = int(a * (ret.size - 1)), int(b * (ret.size - 1))
        if ib <= ia:
            continue
        actual = y[ib] - y[ia]
        expected = slope * (x[ib] - x[ia])
        out.append((it.get("breakdown", {}), float(actual - expected)))
    return out


def eligible(records: list[PerformanceRecord], recipe_id: str) -> list[PerformanceRecord]:
    return [r for r in records if r.recipe_id == recipe_id and r.hours_since_publish >= MIN_AGE_HOURS
            and len(r.retention) >= 10]


def propose_weights(records: list[PerformanceRecord], recipe: dict) -> dict | None:
    recs = eligible(records, recipe["id"])
    if len(recs) < MIN_VIDEOS:
        return None
    rows = [h for r in recs for h in item_holds(r)]
    if len(rows) < MIN_VIDEOS * 2:
        return None
    keys = sorted(recipe["signals"])
    X = np.array([[b.get(k, 0.0) for k in keys] for b, _ in rows])
    y = np.array([h for _, h in rows])
    if X.std(axis=0).max() < 1e-6 or y.std() < 1e-6:
        return None                                              # EC-LEARN-04 no variation
    Xz = (X - X.mean(0)) / (X.std(0) + 1e-9)
    yz = (y - y.mean()) / (y.std() + 1e-9)
    lam = 5.0                                                    # ridge: shrink toward "no change"
    beta = np.linalg.solve(Xz.T @ Xz + lam * np.eye(len(keys)), Xz.T @ yz)
    new = {}
    for k, b in zip(keys, beta):
        w = recipe["signals"][k]
        if w <= 0:
            new[k] = w                                           # disabled stays disabled
            continue
        step = float(np.clip(b, -1, 1)) * MAX_STEP
        new[k] = round(float(np.clip(w * (1 + step), *W_BOUNDS)), 4)
    return {"signals": new, "_evidence": {"videos": len(recs), "items": len(rows),
                                          "beta": dict(zip(keys, map(float, beta)))}}


def propose_length(records: list[PerformanceRecord], recipe: dict) -> dict | None:
    """Shift target length toward the duration band with the best % viewed (advisory)."""
    recs = eligible(records, recipe["id"])
    if len(recs) < MIN_VIDEOS:
        return None
    d = np.array([r.duration for r in recs])
    pct = np.array([r.avg_view_seconds / r.duration if r.duration else 0 for r in recs])
    med = np.median(d)
    short, long_ = pct[d <= med], pct[d > med]
    if short.size < 3 or long_.size < 3:
        return None
    lo, hi = recipe["target_seconds"]["min"], recipe["target_seconds"]["max"]
    if short.mean() > long_.mean() * 1.1:
        hi = max(lo + 5, round(hi * 0.9))
    elif long_.mean() > short.mean() * 1.1:
        hi = round(hi * 1.1)
    else:
        return None
    return {"target_seconds": {"min": lo, "max": hi}}


def write_overlay(overlay_dir: Path, recipe_id: str, patch: dict) -> Path:
    overlay_dir.mkdir(parents=True, exist_ok=True)
    p = overlay_dir / (recipe_id.replace("/", "__") + ".json")
    cur = json.loads(p.read_text()) if p.exists() else {}
    hist = cur.pop("_history", [])
    hist.append({"at": time.time(), "patch": patch})
    body = {**cur, **{k: v for k, v in patch.items() if not k.startswith("_")}, "_history": hist[-20:]}
    p.write_text(json.dumps(body, indent=2))
    return p


def core_proposal(user_patches: list[dict], min_users: int = 3) -> dict | None:
    """Aggregate per-user weight patches into one core proposal (median, needs agreement).

    Promotion into shipped recipes stays a human/CI decision: run the replay
    benchmark (tests/bench) with the proposal before merging.
    """
    if len(user_patches) < min_users:
        return None                                              # EC-LEARN-05
    keys = set().union(*(p["signals"].keys() for p in user_patches))
    agg = {}
    for k in keys:
        vals = [p["signals"][k] for p in user_patches if k in p["signals"]]
        if len(vals) >= min_users:
            agg[k] = round(float(np.median(vals)), 4)
    return {"signals": agg, "_users": len(user_patches)} if agg else None
