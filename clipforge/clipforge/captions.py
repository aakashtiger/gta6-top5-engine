"""Word-synced burned-in captions (ASS / libass).

Defaults come from the measured house style in gta6-top5-engine/house-style.json
(1-2 word pop chunks, all caps, heavy stroke, lower-middle placement).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .models import Word


@dataclass
class Chunk:
    start: float
    end: float
    words: list[Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("{", "(").replace("}", ")").replace("\\", "/")).strip()


def chunk_words(words: list[Word], min_w: int = 1, max_w: int = 3, max_chars: int = 14,
                gap_break: float = 0.4, min_dur: float = 0.25) -> list[Chunk]:
    """Group words into on-screen chunks. Breaks on punctuation, pauses and width."""
    chunks: list[Chunk] = []
    cur: list[Word] = []

    def flush():
        if cur:
            chunks.append(Chunk(cur[0].start, cur[-1].end, list(cur)))
            cur.clear()

    for w in words:
        if not clean(w.text):
            continue                                  # EC-CAP-01 empty tokens from ASR
        if cur:
            joined = len(" ".join(x.text for x in cur + [w]))
            pause = w.start - cur[-1].end
            if len(cur) >= max_w or joined > max_chars or pause > gap_break:
                flush()
        cur.append(w)
        if w.text.rstrip()[-1:] in ".?!," and len(cur) >= min_w:
            flush()
    flush()
    # enforce minimum display time and remove overlaps (EC-CAP-02)
    for i, c in enumerate(chunks):
        if c.end - c.start < min_dur:
            c.end = c.start + min_dur
        if i + 1 < len(chunks) and c.end > chunks[i + 1].start:
            c.end = max(c.start + 0.05, chunks[i + 1].start)
    return chunks


def _ts(t: float) -> str:
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _ass_color(hex_rgb: str, alpha: int = 0) -> str:
    h = hex_rgb.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def to_ass(chunks: list[Chunk], width: int, height: int, style: dict) -> str:
    size = max(18, int(height * style.get("size_ratio", 0.034)))
    margin_v = int(height * (1 - style.get("y_ratio", 0.62)))
    fill, hi = _ass_color(style.get("fill", "#FFFFFF")), _ass_color(style.get("highlight", "#FFE14D"))
    stroke = max(1, int(style.get("stroke_px", 10) * height / 1920))
    font = style.get("font", "Archivo Black")
    caps = style.get("all_caps", True)
    mode = style.get("style", "pop")
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},{size},{fill},{hi},&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,{stroke},2,2,40,40,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    for c in chunks:
        if mode == "karaoke":
            parts = []
            for w in c.words:
                cs = max(1, int(round((w.end - w.start) * 100)))
                parts.append(f"{{\\k{cs}}}{clean(w.text).upper() if caps else clean(w.text)}")
            text = " ".join(parts)
        else:
            body = clean(c.text).upper() if caps else clean(c.text)
            # pop: scale 85% -> 100% over 140 ms (house-style pop_seconds 0.14)
            text = "{\\fscx85\\fscy85\\t(0,140,\\fscx100\\fscy100)}" + body
        lines.append(f"Dialogue: 0,{_ts(c.start)},{_ts(c.end)},Cap,,0,0,0,,{text}")
    return head + "\n".join(lines) + "\n"


def words_in_range(words: list[Word], start: float, end: float, offset: float = 0.0) -> list[Word]:
    """Words inside [start, end], re-timed to start at `offset` (timeline time)."""
    out = []
    for w in words:
        if w.end <= start or w.start >= end:
            continue
        s, e = max(w.start, start), min(w.end, end)
        if e - s < 0.05:
            continue                                   # EC-CAP-03 word clipped by the cut
        out.append(Word(round(s - start + offset, 3), round(e - start + offset, 3), w.text))
    return out
