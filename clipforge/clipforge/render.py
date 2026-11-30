"""Render a Timeline to a finished video with ffmpeg.

Each item is rendered to its own segment (same codec params), then the segments
are concatenated losslessly and loudness-normalised once. Per-segment rendering
keeps failures local: one bad source does not kill the whole export.
"""
from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import captions as cap
from .media import MediaError, probe
from .models import Source, Timeline, TimelineItem, Word

FONTS_DIR = Path(__file__).parent / "assets" / "fonts"
SIZES = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080), "4:5": (1080, 1350)}


@dataclass
class RenderOpts:
    aspect: str = "9:16"
    scale: float = 1.0          # tests render at 0.25 for speed
    fps: int = 30
    crf: int = 20
    preset: str = "veryfast"
    target_lufs: float = -14.0
    framing: str = "auto"       # auto | fill | fit | facecam_split | speaker | action
    duck_gain: float = 0.25

    @property
    def size(self) -> tuple[int, int]:
        w, h = SIZES[self.aspect]
        return int(w * self.scale) // 2 * 2, int(h * self.scale) // 2 * 2


def _run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise MediaError(f"ffmpeg failed: {r.stderr.decode()[-800:]}")


def framing_filter(mode: str, src_w: int, src_h: int, W: int, H: int, meta: dict) -> tuple[str, str]:
    """Return (filter_graph_from_[0:v]_to_[v], resolved_mode)."""
    src_ar, dst_ar = src_w / max(src_h, 1), W / H
    if mode in ("auto", "speaker", "action"):
        # MVP: face/ball tracking not wired yet -> pick the safe option.
        # Close aspect -> fill; very different (16:9 into 9:16) -> blurred fit so no action is cropped.
        mode = "fill" if abs(src_ar - dst_ar) < 0.25 else "fit"
    if mode == "facecam_split":
        fc, gm = meta.get("facecam_rect"), meta.get("game_rect")
        if not fc:
            mode = "fit"                                 # EC-RENDER-02 no facecam rect known
        else:
            gm = gm or [0, 0, 1, 1]
            top_h = int(H * 0.4) // 2 * 2
            def crop(r):
                x, y, w, h = r
                return f"crop=iw*{w}:ih*{h}:iw*{x}:ih*{y}"
            return (f"[0:v]split=2[a][b];"
                    f"[a]{crop(fc)},scale={W}:{top_h}:force_original_aspect_ratio=increase,crop={W}:{top_h}[t];"
                    f"[b]{crop(gm)},scale={W}:{H - top_h}:force_original_aspect_ratio=increase,crop={W}:{H - top_h}[g];"
                    f"[t][g]vstack[v]"), "facecam_split"
    if mode == "fill":
        return f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}[v]", "fill"
    # fit: sharp foreground over blurred, filled background
    return (f"[0:v]split=2[bg][fg];"
            f"[bg]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=20:2[bgb];"
            f"[fg]scale={W}:{H}:force_original_aspect_ratio=decrease[fgs];"
            f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2[v]"), "fit"


def render_item(item: TimelineItem, src: Source, out: Path, opts: RenderOpts, style: dict,
                narration_words: list[Word] | None = None) -> dict:
    if not src.local_path or not Path(src.local_path).exists():
        raise MediaError(f"source {src.id} not downloaded")      # EC-RENDER-01
    media_path, seek = src.local_path, item.start
    for hq in src.meta.get("hq", []):                             # full-quality section covering this item
        if hq["start"] <= item.start and hq["end"] >= item.end and Path(hq["path"]).exists():
            media_path, seek = hq["path"], item.start - hq["t0"]
            break
    info = probe(media_path)
    W, H = opts.size
    dur = round(item.end - item.start, 3)
    if dur <= 0.2:
        raise MediaError(f"item {item.id} has no duration")
    vgraph, mode = framing_filter(src.meta.get("framing", opts.framing), info["width"], info["height"], W, H, src.meta)
    vgraph += f";[v]fps={opts.fps},setsar=1,format=yuv420p[v2]"

    report = {"item": item.id, "framing": mode, "flags": [], "source_height": info["height"],
              "quality": "full" if media_path != src.local_path else "analysis_copy"}
    # captions: narration words take priority over native speech
    words = narration_words if narration_words else cap.words_in_range(src.words, item.start, item.end)
    if item.captions and words and style.get("style", "pop") != "none":
        chunks = cap.chunk_words(words, *style.get("words_per_chunk", [1, 3]), max_chars=style.get("max_chars", 14))
        if mode == "fit":           # captions go in the empty blurred band, not over the action
            style = {**style, "y_ratio": style.get("y_ratio_fit", 0.80)}
        ass_path = out.with_suffix(".ass")                       # EC-RENDER-03 simple path, no specials
        ass_path.write_text(cap.to_ass(chunks, W, H, style), encoding="utf-8")
        vgraph += f";[v2]ass={ass_path.as_posix()}:fontsdir={FONTS_DIR.as_posix()}[vout]"
    else:
        vgraph += ";[v2]null[vout]"

    cmd = ["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0.0, seek):.3f}", "-t", f"{dur:.3f}", "-i", media_path]
    n_inputs = 1
    if info["has_audio"]:
        native = f"[0:a]aresample=48000,aformat=channel_layouts=stereo,volume={item.native_gain}[na]"
    else:
        cmd += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]  # EC-MEDIA-02
        native = f"[{n_inputs}:a]anull[na]"
        n_inputs += 1
        report["flags"].append("silent_source")
    agraph = native
    if item.narration_audio and Path(item.narration_audio).exists():
        cmd += ["-i", item.narration_audio]
        ni = n_inputs
        n_inputs += 1
        nd = probe(item.narration_audio)["duration"]
        if nd > dur + 0.05:
            report["flags"].append("narration_truncated")          # EC-NARR-01
        agraph += (f";[{ni}:a]aresample=48000,aformat=channel_layouts=stereo,apad,atrim=0:{dur}[vo];"
                   f"[vo]asplit=2[vo1][vo2];"
                   f"[na][vo1]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=300[duck];"
                   f"[duck][vo2]amix=inputs=2:duration=first:normalize=0[aout]")
    else:
        agraph += ";[na]anull[aout]"

    cmd += ["-filter_complex", vgraph + ";" + agraph, "-map", "[vout]", "-map", "[aout]",
            "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", opts.preset, "-crf", str(opts.crf),
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart", str(out)]
    _run(cmd)
    return report


def render_timeline(tl: Timeline, sources: dict[str, Source], out_path: str | Path, opts: RenderOpts,
                    style: dict, narration_words: dict[str, list[Word]] | None = None) -> dict:
    out_path = Path(out_path)
    work = out_path.parent / (out_path.stem + "_parts")
    work.mkdir(parents=True, exist_ok=True)
    reports, parts = [], []
    items = list(tl.items)
    if tl.cold_open:                                  # peak-first open, rendered like any clip
        co = tl.cold_open
        items.insert(0, TimelineItem(co["candidate_id"], co["source_id"], co["start"], co["end"], id="cold_open",
                                     label="cold open", narration_audio=tl.cold_open_audio,
                                     native_gain=0.35 if tl.cold_open_audio else 1.0))
    for i, item in enumerate(items):
        part = work / f"{i:03d}.mp4"
        try:
            reports.append(render_item(item, sources[item.source_id], part, opts, style,
                                       (narration_words or {}).get(item.id)))
            parts.append(part)
        except MediaError as e:                                    # EC-RENDER-04 one bad item
            reports.append({"item": item.id, "error": str(e)})
    if not parts:
        raise MediaError("no item rendered")
    listing = work / "concat.txt"
    listing.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in parts))
    joined = work / "joined.mp4"
    _run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(joined)])
    _run(["ffmpeg", "-v", "error", "-y", "-i", str(joined), "-c:v", "copy",
          "-af", f"loudnorm=I={opts.target_lufs}:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
          "-movflags", "+faststart", str(out_path)])
    shutil.rmtree(work, ignore_errors=True)
    final = probe(out_path)
    return {"path": str(out_path), "duration": final["duration"], "items": reports,
            "failed": [r for r in reports if "error" in r]}
