"""Memory that outlives a project. Ported from gta6-top5-engine rejections.py and failures.py.

Rejections (STORYTELLING 3.9): "a gate that forgets is not a gate". When a user
rejects a clip, the event is blocked by canonical URL, by file SHA-256 and by
event_key, with no expiry, so it cannot come back through a re-download, a new
link or a renamed upload.

Failures: every failed render/qualification is a fact about the footage. The
second identical failure is a process bug, not bad luck, so recurrence is
counted and retries are bounded (MAX_RETRIES).
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

MAX_RETRIES = {"clip": 2, "export": 2, "qualify": 2}


def canonical(url: str) -> str:
    """Same video, many URLs: youtu.be, shorts, m., tracking params (EC-LEDGER-01)."""
    if not url or not re.match(r"^https?://", url):
        return url or ""
    u = urlparse(url)
    host = (u.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    if host in ("youtu.be",):
        return f"youtube:{u.path.strip('/')}"
    if host.endswith("youtube.com"):
        q = parse_qs(u.query)
        if "v" in q:
            return f"youtube:{q['v'][0]}"
        m = re.match(r"/(shorts|live|embed)/([^/?#]+)", u.path)
        if m:
            return f"youtube:{m.group(2)}"
    return f"{host}{u.path.rstrip('/')}".lower()


def sha256(path: str | Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


class Rejections:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.rows: list[dict] = json.loads(self.path.read_text()) if self.path.exists() else []

    def add(self, url: str, reason: str, event_key: str = "", file_sha: str = "", window: tuple | None = None) -> dict:
        if len(reason.split()) < 2:
            raise ValueError("say why in a few words; the reason is evidence for next time")   # EC-LEDGER-02
        row = {"url": canonical(url), "sha256": file_sha, "event_key": event_key, "reason": reason,
               "window": list(window) if window else None, "at": time.time()}
        self.rows.append(row)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.rows, indent=1))
        return row

    def find(self, url: str = "", event_key: str = "", file_sha: str = "", window: tuple | None = None) -> dict | None:
        cu = canonical(url)
        for r in self.rows:
            if event_key and r["event_key"] and r["event_key"] == event_key:
                return r
            same_media = (cu and r["url"] == cu) or (file_sha and r["sha256"] == file_sha)
            if not same_media:
                continue
            if r["window"] is None or window is None:
                return r if r["window"] is None else None
            a, b = r["window"]
            if min(b, window[1]) - max(a, window[0]) > 0.5 * min(b - a, window[1] - window[0]):
                return r                                  # same stretch of the same media (EC-LEDGER-03)
        return None


class Failures:
    _ID = re.compile(r"\b[0-9a-f]{8,}\b", re.I)
    _NUM = re.compile(r"\d+(?:\.\d+)?")

    def __init__(self, path: Path):
        self.path = Path(path)

    @classmethod
    def normalise(cls, error: str) -> str:
        return cls._NUM.sub("N", cls._ID.sub("ID", error.strip().lower()))[:200]

    def log(self, kind: str, error: str, **ctx) -> dict:
        fp = self.normalise(error)
        prior = sum(1 for r in self.rows() if r["fingerprint"] == fp)
        row = {"kind": kind, "error": error[:500], "fingerprint": fp, "recurrence": prior + 1, "at": time.time(), **ctx}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as f:
            f.write(json.dumps(row) + "\n")
        return row

    def rows(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(x) for x in self.path.read_text().splitlines() if x.strip()]

    def recurring(self, threshold: int = 2) -> dict[str, int]:
        counts: dict[str, int] = {}
        for r in self.rows():
            counts[r["fingerprint"]] = counts.get(r["fingerprint"], 0) + 1
        return {k: v for k, v in counts.items() if v >= threshold}

    def allow_retry(self, kind: str, key: str) -> bool:
        used = sum(1 for r in self.rows() if r["kind"] == kind and r.get("key") == key)
        return used < MAX_RETRIES.get(kind, 2)                                  # EC-LEDGER-04
