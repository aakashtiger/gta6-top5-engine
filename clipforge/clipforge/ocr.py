"""On-screen text: scoreboards, HUD counters, prices, product names, event banners.

Optional. Uses RapidOCR when installed (pip install rapidocr-onnxruntime); without it
the on-screen-text evidence is simply absent and nothing is penalised (EC-EVID-01).

Cost control: OCR runs only when the format's moment types actually use on-screen
text, samples sparsely (every 2 s by default), and reads a downscaled frame.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

_engine = None


def available() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


def wanted(recipe: dict) -> bool:
    """Does any moment type of this format weight on-screen text?"""
    from .moments import moment_types
    return any(m["weights"].get(k, 0) > 0 for m in moment_types(recipe) for k in ("ocr_event", "ocr_text"))


def _ocr():
    global _engine
    if _engine is None:
        from rapidocr_onnxruntime import RapidOCR
        _engine = RapidOCR()
    return _engine


def enabled() -> bool:
    import os
    return os.environ.get("CLIPFORGE_OCR", "auto").lower() not in ("0", "off", "false", "no")


def read_frame(path: str, t: float, width: int = 640, min_conf: float = 0.6) -> list[tuple[float, str, float, float]]:
    """OCR one frame at source time t."""
    with tempfile.TemporaryDirectory() as td:
        f = f"{td}/f.jpg"
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0.0, t):.3f}", "-i", path, "-frames:v", "1",
                            "-vf", f"scale={width}:-2", "-q:v", "5", f], capture_output=True)
        if r.returncode != 0 or not Path(f).exists():
            return []
        try:
            res, _ = _ocr()(f)
        except Exception:
            return []                                     # EC-OCR-02 one bad frame
        if not res:
            return []
        import numpy as np
        from PIL import Image
        w, h = Image.open(f).size
        out = []
        for box, text, conf in res:
            if float(conf) < min_conf or not str(text).strip():
                continue
            b = np.array(box, dtype=float)
            out.append((round(t, 2), str(text).strip(), round(float(b[:, 0].mean() / w), 3), round(float(b[:, 1].mean() / h), 3)))
        return out


def _digits_at(items, x, y, tol=0.06):
    import re
    for _, text, ix, iy in items:
        if abs(ix - x) < tol and abs(iy - y) < tol:
            d = re.sub(r"\D", "", text)
            if d:
                return d
    return None


def scan(path: str, duration: float, max_frames: int = 240, min_every: float = 3.0, refine_to: float = 2.0,
         reader=None) -> list[tuple[float, str, float, float]]:
    """[(t, text, x_center 0..1, y_center 0..1)] across the source.

    Reading a frame costs about half a second, so frames are the budget (EC-OCR-01):
    a sparse pass of at most `max_frames`, then bisection between two samples wherever a
    number at a fixed screen position changed, to place the change within `refine_to` seconds.
    """
    if reader is None and not available():
        return []
    reader = reader or (lambda t: read_frame(path, t))
    every = max(min_every, duration / max_frames)
    times = [round(i * every, 2) for i in range(int(duration // every) + 1) if i * every < duration]
    samples = {t: reader(t) for t in times}
    if every > refine_to:
        import re
        for a, b in zip(times, times[1:]):
            for _, text, x, y in samples[a]:
                da = re.sub(r"\D", "", text)
                if not da:
                    continue
                db = _digits_at(samples[b], x, y)
                if db is None or db == da:
                    continue
                lo, hi = a, b                              # the number at (x, y) changed between a and b
                while hi - lo > refine_to:
                    mid = round((lo + hi) / 2, 2)
                    if mid not in samples:
                        samples[mid] = reader(mid)
                    dm = _digits_at(samples[mid], x, y)
                    if dm == da:
                        lo = mid
                    else:
                        hi = mid
                break                                      # one refinement per interval is enough
    return [item for t in sorted(samples) for item in samples[t]]
