"""Synthetic footage with ground truth.

`moment_video`: 60 s, calm grey + low noise, with an EVENT at 30-34 s
(loud audio burst + high-motion test pattern). Any detector worth shipping must
put its best clip around 30-34 s with setup before 30 s.
"""
from __future__ import annotations

import os
import subprocess

os.environ.setdefault("CLIPFORGE_OCR", "off")     # half a second per frame; tests that need OCR enable it
from pathlib import Path

import pytest

from clipforge.models import Source, Word
from clipforge.recipes import load_catalog


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def make_moment_video(path: Path, total=60, ev_start=30, ev_len=4, w=320, h=180, audio=True):
    """A real happening: on a high-contrast scene, an object moves for 2 s at ev_start, then
    rests somewhere new (a settled, visible state change), with a loud burst. No hard cuts."""
    bw, bh = max(8, w // 8), max(8, h // 8)
    x0, x1 = w // 10, w - w // 10 - bw
    y = h // 2 - bh // 2
    move = f"if(lt(t,{ev_start}),{x0},if(lt(t,{ev_start + 2}),{x0}+(t-{ev_start})/2*({x1 - x0}),{x1}))"
    v = (f"smptebars=s={w}x{h}:d={total}:r=30[bg];color=c=white:s={bw}x{bh}:d={total}:r=30[box];"
         f"[bg][box]overlay=x='{move}':y={y}[v]")
    pre, post = ev_start, total - ev_start - ev_len
    if audio:
        a = (f"anoisesrc=d={pre}:a=0.02:r=48000[a0];"
             f"sine=f=440:d={ev_len}:r=48000,volume=6[s1];anoisesrc=d={ev_len}:a=0.4:r=48000[n1];"
             f"[s1][n1]amix=inputs=2[a1];anoisesrc=d={post}:a=0.02:r=48000[a2];"
             f"[a0][a1][a2]concat=n=3:v=0:a=1[a]")
        ff("-f", "lavfi", "-i", "nullsrc", "-filter_complex", v + ";" + a, "-map", "[v]", "-map", "[a]",
           "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-t", str(total), str(path))
    else:
        ff("-f", "lavfi", "-i", "nullsrc", "-filter_complex", v, "-map", "[v]",
           "-c:v", "libx264", "-preset", "ultrafast", "-t", str(total), str(path))
    return path


def speech_words(total=60, ev=30):
    """A sentence every ~4 s; the hook phrase lands inside the event."""
    words, t = [], 1.0
    hooks = [(ev - 1.4, "wait wait look at this"), (ev + 1.0, "no way that is insane!")]
    while t < total - 2:
        text = "and here we keep driving around the city."
        if hooks and t >= hooks[0][0] - 3.5:
            t, text = hooks.pop(0)
        for tok in text.split():
            words.append(Word(round(t, 2), round(t + 0.3, 2), tok))
            t += 0.35
        t += 0.6
    return words


@pytest.fixture(scope="session")
def catalog():
    return load_catalog()


@pytest.fixture(scope="session")
def media_dir(tmp_path_factory):
    return tmp_path_factory.mktemp("media")


@pytest.fixture(scope="session")
def moment_video(media_dir):
    return make_moment_video(media_dir / "moment.mp4")


@pytest.fixture(scope="session")
def silent_video(media_dir):
    return make_moment_video(media_dir / "silent.mp4", audio=False)


@pytest.fixture(scope="session")
def vertical_video(media_dir):
    return make_moment_video(media_dir / "vertical.mp4", w=180, h=320)


@pytest.fixture
def moment_source(moment_video):
    return Source(url=str(moment_video), local_path=str(moment_video), duration=60.0,
                  title="test stream", creator="alice", words=speech_words())


class FakeLLM:
    """Deterministic judge: likes clips containing the event, rejects the rest."""

    def __init__(self, event=(30, 34), fail=False, narration=None):
        self.event, self.fail, self.calls, self.narration = event, fail, [], narration

    def complete(self, task, system, user, images=None, max_tokens=1200):
        self.calls.append((task, bool(images)))
        if self.fail:
            raise ConnectionError("provider down")
        if task == "narration":
            return self.narration or '{"hook": "Watch what happens next.", "items": []}'
        import re
        m = re.search(r"CLIP: ([0-9.]+)s", user)
        hit = "no way" in user or "insane" in user
        return ('```json\n{"score": %d, "verdict": "%s", "setup_visible": true, "payoff_visible": %s,'
                ' "needs_outside_context": false, "trim": {"start_delta": -0.5, "end_delta": 0.5},'
                ' "hook_line": "He did not see that coming", "label": "the big one", "reason": "clear payoff",}\n```'
                % (9 if hit else 3, "keep" if hit else "reject", "true" if hit else "false"))
