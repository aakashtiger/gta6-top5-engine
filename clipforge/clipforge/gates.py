"""Frame-level qualification for finalists. Ported from gta6-top5-engine.

    happening   (happening.py)  did a subject visibly change state, legibly, then settle?
                                "energy answers 'is something moving?', happening answers
                                'did something happen?'"
    boundaries  (SOP 7)         first/last frames stable and not black; no cut mid-motion
    claims      (claims.py)     every number the narration states is readable on screen

Thresholds are the ones calibrated in the original repo. Each gate returns a
report with `passed` and the exact reasons; nothing here guesses what a scene
means. Gates marked "advise" in a recipe report without excluding (EC-GATE-01).
"""
from __future__ import annotations

import re
import subprocess

import numpy as np

RULES = {                       # happening.py DEFAULT_RULES
    "min_contrast": 38.0, "max_dark_fraction": 0.72, "min_state_change": 4.0,
    "min_active_fraction": 0.012, "max_active_fraction": 0.72, "min_action_share": 0.30,
    "settle_ratio": 0.78, "settle_window_seconds": 1.20, "sample_fps": 8,
}
W, H = 160, 90


def frames(path: str, start: float, end: float, fps: float = 8) -> tuple[np.ndarray, np.ndarray]:
    """Grayscale (n, H, W) float frames and their source times."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{max(0.2, end - start):.3f}",
                        "-i", path, "-an", "-vf", f"fps={fps},scale={W}:{H},format=gray", "-f", "rawvideo", "-"],
                       capture_output=True)
    raw = np.frombuffer(r.stdout, dtype=np.uint8)
    n = raw.size // (W * H)
    f = raw[: n * W * H].reshape(n, H, W).astype(np.float32)
    return f, start + np.arange(n) / fps


def camera_move(prev: np.ndarray, cur: np.ndarray, max_shift: int = 8) -> float:
    """How much of the frame change a whole-frame shift explains (1 = pure camera move).

    A pan over flat colour only changes pixels at edges, so "active area" alone calls it
    local. If shifting the previous frame reproduces the current one, it was the camera.
    """
    base = float(np.abs(cur - prev).mean())
    if base < 1.0:
        return 0.0
    m = max_shift
    c = cur[m:-m, m:-m]
    best = base
    for dx in range(-m, m + 1):
        for dy in (-2, -1, 0, 1, 2):
            if dx == 0 and dy == 0:
                continue
            p = prev[m + dy:prev.shape[0] - m + dy, m + dx:prev.shape[1] - m + dx]
            best = min(best, float(np.abs(c - p).mean()))
    return max(0.0, 1.0 - best / base)


def _rows(f: np.ndarray, t: np.ndarray, grid: int = 8) -> list[dict]:
    rows = []
    for i in range(1, len(f)):
        d = np.abs(f[i] - f[i - 1])
        bh, bw = H // grid, W // grid
        blocks = d[: bh * grid, : bw * grid].reshape(grid, bh, grid, bw).mean(axis=(1, 3))
        active = blocks > 8.0
        ys, xs = np.nonzero(active)
        cx = float((xs.mean() + 0.5) / grid) if xs.size else 0.5
        rows.append({"t": float((t[i] + t[i - 1]) / 2), "coarse": float(d.mean()),
                     "active": float(active.mean()), "cx": cx, "frame": f[i], "prev": f[i - 1]})
    return rows


def _nearest(rows, t):
    return min(rows, key=lambda r: abs(r["t"] - t))


def legibility(frame: np.ndarray) -> dict:
    return {"luminance": float(frame.mean()), "contrast": float(frame.std()),
            "dark_fraction": float((frame < 25).mean())}


def happening(path: str, clip: tuple[float, float], onset: float, action: float, consequence: float,
              crop_width_frac: float | None = None, rules: dict | None = None) -> dict:
    """Times in SOURCE seconds. crop_width_frac: share of source width the vertical crop keeps."""
    R = {**RULES, **(rules or {})}
    f, t = frames(path, clip[0], clip[1], R["sample_fps"])
    rep: dict = {"gate": "happening", "failures": []}
    if len(f) < 4:
        rep["failures"].append("could not decode enough frames")               # EC-GATE-02
        rep["passed"] = False
        return rep
    rows_all = _rows(f, t)
    # EC-GATE-10 a hard cut changes the whole frame; it is an edit, never the action
    rows = [r for r in rows_all if r["active"] < 0.95] or rows_all
    rep["cuts_ignored"] = len(rows_all) - len(rows)
    fail = rep["failures"].append
    win = [r for r in rows if onset - 0.2 <= r["t"] <= consequence + 0.2] or rows
    peak = max(r["coarse"] for r in win) or 1e-9
    act = max((r for r in rows if abs(r["t"] - action) <= 1.0), key=lambda r: r["coarse"], default=_nearest(rows, action))
    rep["action_share"] = round(act["coarse"] / peak, 3)
    if act["coarse"] < peak * R["min_action_share"]:
        fail(f"declared action is only {act['coarse'] / peak:.0%} of the window peak")
    rep["camera_move"] = round(camera_move(act["prev"], act["frame"]), 3)
    if rep["camera_move"] > 0.65:
        fail("the change at the action is a camera move (pan/tilt), not a happening")   # EC-GATE-11
    rep["active_fraction"] = round(act["active"], 3)
    if not R["min_active_fraction"] <= act["active"] <= R["max_active_fraction"]:
        fail(f"action covers {act['active']:.0%} of the frame: expected a local change, "
             "not a camera move, a cut or a still frame")                     # EC-GATE-03
    for label, row in (("action", act), ("consequence", _nearest(rows, consequence))):
        lg = legibility(row["frame"])
        rep[f"{label}_legibility"] = {k: round(v, 3) for k, v in lg.items()}
        if lg["contrast"] < R["min_contrast"]:
            fail(f"{label} frame too flat to read (contrast {lg['contrast']:.0f})")
        if lg["dark_fraction"] > R["max_dark_fraction"]:
            fail(f"{label} frame mostly black ({lg['dark_fraction']:.0%})")  # EC-GATE-04 death screens
    limit = act["coarse"] * R["settle_ratio"]
    after_rows = [r for r in rows if consequence - 0.1 <= r["t"] <= consequence + R["settle_window_seconds"] + 0.4]
    need = max(2, int(round(0.4 * R["sample_fps"])))          # EC-GATE-12 calm must be sustained, not one still frame
    run = best = 0
    for r in after_rows:
        run = run + 1 if r["coarse"] <= limit else 0
        best = max(best, run)
    rep["settle_run_s"] = round(best / R["sample_fps"], 2)
    if best < need:
        fail("motion never settles after the action: the cut ends on movement")  # EC-GATE-05
    before, after = _nearest(rows, onset)["frame"], _nearest(rows, min(consequence + 0.5, t[-1]))["frame"]
    change = float(np.abs(after - before).mean())
    rep["state_change"] = round(change, 2)
    if change < R["min_state_change"]:
        fail(f"no real before/after change (state difference {change:.1f})")  # EC-GATE-06
    if crop_width_frac and crop_width_frac < 1:
        lo, hi = 0.5 - crop_width_frac / 2, 0.5 + crop_width_frac / 2
        rep["action_center_x"] = round(act["cx"], 3)
        if not lo <= act["cx"] <= hi:
            rep["needs_reframe"] = True                                        # framing aid, not a failure
    rep["passed"] = not rep["failures"]
    return rep


def boundaries(path: str, clip: tuple[float, float]) -> dict:
    """SOP 7: first and last frames stable, legible, not black, not mid-motion."""
    f, t = frames(path, clip[0], clip[1], 8)
    rep: dict = {"gate": "boundaries", "failures": []}
    if len(f) < 6:
        rep["passed"] = True
        rep["note"] = "too short to judge boundaries"
        return rep
    rows = _rows(f, t)
    peak = max(r["coarse"] for r in rows) or 1e-9
    for label, frame, motion in (("first", f[0], rows[0]["coarse"]), ("last", f[-1], rows[-1]["coarse"])):
        if frame.mean() < 6:
            rep["failures"].append(f"{label} frame is black")                 # EC-GATE-07
        if motion > 0.8 * peak and peak > 3:
            rep["failures"].append(f"{label} frame is mid-motion")             # EC-GATE-08
    rep["passed"] = not rep["failures"]
    return rep


NUM_RE = re.compile(r"[$₹€£]?\s?\d[\d,]*(?:\.\d+)?\s?(?:k|m|%)?|\b\d+\s?/\s?\d+\b", re.I)


def numbers(text: str) -> set[str]:
    return {re.sub(r"[^\d./%km]", "", m.group(0).lower()).rstrip(".") for m in NUM_RE.finditer(text or "")} - {""}


def claims(narration: str, ocr_texts: list[str]) -> dict:
    """claims.py: an exact number in the narration must be readable on screen in the clip."""
    said = numbers(narration)
    shown = set().union(*[numbers(t) for t in ocr_texts]) if ocr_texts else set()
    missing = sorted(n for n in said if n not in shown)
    return {"gate": "claims", "said": sorted(said), "shown": sorted(shown),
            "failures": [f"narration says {n} but no frame shows it" for n in missing],   # EC-GATE-09
            "passed": not missing}
