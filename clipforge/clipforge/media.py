"""Thin, testable wrappers around ffprobe/ffmpeg. No business logic here."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np


class MediaError(RuntimeError):
    pass


def _run(cmd: list[str], timeout: float = 600) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
    except FileNotFoundError as e:  # EC-ENV-01 ffmpeg missing
        raise MediaError(f"{cmd[0]} not installed") from e


def require_tools() -> None:
    for t in ("ffmpeg", "ffprobe"):
        if not shutil.which(t):
            raise MediaError(f"{t} not found on PATH")


def probe(path: str | Path) -> dict:
    r = _run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    if r.returncode != 0:
        raise MediaError(f"ffprobe failed on {path}: {r.stderr.decode()[-300:]}")  # EC-MEDIA-01
    data = json.loads(r.stdout)
    v = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    dur = float(data["format"].get("duration") or (v or {}).get("duration") or 0)
    fps = 0.0
    if v and v.get("avg_frame_rate", "0/0") != "0/0":
        n, d = v["avg_frame_rate"].split("/")
        fps = float(n) / float(d) if float(d) else 0.0
    rot = 0
    for sd in (v or {}).get("side_data_list", []) or []:
        rot = int(sd.get("rotation", 0) or 0)
    w, h = (v or {}).get("width", 0), (v or {}).get("height", 0)
    if abs(rot) in (90, 270):  # EC-MEDIA-04 phone footage with rotation metadata
        w, h = h, w
    return {"duration": dur, "width": w, "height": h, "fps": fps,
            "has_video": v is not None, "has_audio": a is not None,
            "sample_rate": int(a["sample_rate"]) if a else 0}


def audio_pcm(path: str | Path, sr: int = 16000, start: float = 0.0, dur: float | None = None) -> np.ndarray:
    """Mono float32 PCM. Empty array when the file has no audio (EC-MEDIA-02)."""
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}"]
    if dur:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-i", str(path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    r = _run(cmd)
    if r.returncode != 0:
        if b"does not contain any stream" in r.stderr or b"Output file #0 does not contain" in r.stderr \
                or b"matches no streams" in r.stderr:
            return np.zeros(0, dtype=np.float32)
        raise MediaError(r.stderr.decode()[-300:])
    return np.frombuffer(r.stdout, dtype=np.float32)


def scene_cuts(path: str | Path, threshold: float = 0.3) -> list[float]:
    """Timestamps of hard cuts via ffmpeg's scene score."""
    r = _run(["ffmpeg", "-v", "info", "-i", str(path), "-an",
              "-vf", f"scale=320:-2,select='gt(scene,{threshold})',showinfo", "-f", "null", "-"])
    return [float(m) for m in re.findall(rb"pts_time:([0-9.]+)", r.stderr)]


def motion_series(path: str | Path, duration: float, fps_sample: float = 2.0) -> np.ndarray:
    """Per-second mean frame difference (0..1). Cheap proxy for on-screen action."""
    w, h = 64, 36
    r = _run(["ffmpeg", "-v", "error", "-i", str(path), "-an",
              "-vf", f"fps={fps_sample},scale={w}:{h},format=gray", "-f", "rawvideo", "-"])
    raw = np.frombuffer(r.stdout, dtype=np.uint8)
    n = raw.size // (w * h)
    bins = int(np.ceil(duration)) or 1
    out = np.zeros(bins, dtype=np.float32)
    if n < 2:
        return out
    frames = raw[: n * w * h].reshape(n, h, w).astype(np.float32)
    diff = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2)) / 255.0
    t = (np.arange(1, n) / fps_sample).astype(int)
    for ti, d in zip(t, diff):
        if ti < bins:
            out[ti] = max(out[ti], d)
    return out


def histogram_series(path: str | Path, duration: float, bins: int = 16) -> np.ndarray:
    """(seconds, 3*bins) normalised colour histograms at 1 fps. Feeds visual novelty."""
    w, h = 48, 27
    r = _run(["ffmpeg", "-v", "error", "-i", str(path), "-an",
              "-vf", f"fps=1,scale={w}:{h},format=rgb24", "-f", "rawvideo", "-"])
    raw = np.frombuffer(r.stdout, dtype=np.uint8)
    n = raw.size // (w * h * 3)
    if n == 0:
        return np.zeros((0, 3 * bins), np.float32)
    px = raw[: n * w * h * 3].reshape(n, w * h, 3)
    out = np.zeros((n, 3 * bins), np.float32)
    for c in range(3):
        idx = (px[:, :, c].astype(np.int32) * bins) // 256
        for i in range(n):
            out[i, c * bins:(c + 1) * bins] = np.bincount(idx[i], minlength=bins) / (w * h)
    return out[: int(np.ceil(duration)) or 1]


def extract_frames(path: str | Path, times: list[float], out_dir: str | Path, width: int = 480) -> list[Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, t in enumerate(times):
        p = out_dir / f"f{i:02d}_{t:08.2f}.jpg"
        _run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0, t):.3f}", "-i", str(path),
              "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "4", str(p)])
        if p.exists():
            paths.append(p)
    return paths


def contact_sheet(path: str | Path, start: float, end: float, out: str | Path, n: int = 6) -> Path | None:
    """One image of n frames across [start, end]: what the vision judge looks at."""
    out = Path(out)
    step = (end - start) / max(n, 1)
    frames = extract_frames(path, [start + step * (i + 0.5) for i in range(n)], out.parent / (out.stem + "_frames"))
    if not frames:
        return None
    inputs = []
    for f in frames:
        inputs += ["-i", str(f)]
    cols = 3
    def _pos(i: int) -> str:
        x = "+".join(["w0"] * (i % cols)) or "0"
        y = "+".join(["h0"] * (i // cols)) or "0"
        return f"{x}_{y}"
    if len(frames) == 1:
        shutil.copy(frames[0], out)
        return out
    layout = "|".join(_pos(i) for i in range(len(frames)))
    r = _run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex",
              f"xstack=inputs={len(frames)}:layout={layout}:fill=black",
              "-frames:v", "1", "-q:v", "4", str(out)])
    if r.returncode != 0 or not out.exists():
        shutil.copy(frames[0], out)
    return out
