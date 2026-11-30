"""Timeline edits: the operations behind review.

The UI and the chat client ("drop clip 3", "make the hook punchier", "replace
the second one with something funnier") both reduce to these ops. Every op is
validated, recorded in history, and bumps the version so a renderer never
exports a stale timeline (EC-TL-05).
"""
from __future__ import annotations

from .models import Candidate, Source, Timeline, TimelineItem


class EditError(ValueError):
    pass


def from_candidates(recipe: dict, picked: list[Candidate]) -> Timeline:
    tl = Timeline(recipe_id=recipe["id"])
    n = len(picked)
    for i, c in enumerate(picked):
        label = c.judge.get("label", "") if c.judge else ""
        if recipe["archetype"] == "ranked_list":
            label = f"#{n - i}" + (f" {label}" if label else "")
        tl.items.append(TimelineItem(c.id, c.source_id, c.start, c.end, label=label))
    return tl


def _find(tl: Timeline, item_id: str) -> int:
    for i, it in enumerate(tl.items):
        if it.id == item_id:
            return i
    raise EditError(f"no item {item_id}")                                   # EC-TL-01


def _commit(tl: Timeline, op: dict) -> Timeline:
    tl.version += 1
    tl.history.append({**op, "version": tl.version})
    return tl


def remove(tl: Timeline, item_id: str, recipe: dict) -> Timeline:
    i = _find(tl, item_id)
    if len(tl.items) - 1 < recipe["items"]["min"]:
        raise EditError(f"{recipe['id']} needs at least {recipe['items']['min']} items; "
                        "replace instead of removing")                    # EC-TL-02
    tl.items.pop(i)
    return _commit(tl, {"op": "remove", "item": item_id})


def move(tl: Timeline, item_id: str, to_index: int) -> Timeline:
    i = _find(tl, item_id)
    if not 0 <= to_index < len(tl.items):
        raise EditError("index out of range")
    tl.items.insert(to_index, tl.items.pop(i))
    return _commit(tl, {"op": "move", "item": item_id, "to": to_index})


def replace(tl: Timeline, item_id: str, cand: Candidate) -> Timeline:
    i = _find(tl, item_id)
    if tl.items[i].locked:
        raise EditError("item is locked")                                   # EC-TL-03
    if any(it.candidate_id == cand.id for it in tl.items):
        raise EditError("candidate already in timeline")                    # EC-TL-04 duplicate event
    old = tl.items[i]
    tl.items[i] = TimelineItem(cand.id, cand.source_id, cand.start, cand.end, label=old.label,
                               native_gain=old.native_gain, captions=old.captions)
    return _commit(tl, {"op": "replace", "item": item_id, "with": cand.id})


def trim(tl: Timeline, item_id: str, sources: dict[str, Source], recipe: dict,
         start_delta: float = 0.0, end_delta: float = 0.0, peak: float | None = None) -> Timeline:
    i = _find(tl, item_id)
    it = tl.items[i]
    s, e = it.start + start_delta, it.end + end_delta
    dur_src = sources[it.source_id].duration or e
    s, e = max(0.0, s), min(dur_src, e)
    if e - s < 1.0:
        raise EditError("trim leaves less than 1 s")                       # EC-TL-06
    if peak is not None and not (s < peak < e):
        raise EditError("trim would cut the payoff out")                   # EC-TL-07
    if e - s > recipe["clip_seconds"]["max"] * 1.5:
        raise EditError("item far longer than this format allows")
    it.start, it.end = round(s, 2), round(e, 2)
    it.narration_audio = None                                              # stale TTS must re-render
    return _commit(tl, {"op": "trim", "item": item_id, "start_delta": start_delta, "end_delta": end_delta})


def set_narration(tl: Timeline, item_id: str | None, text: str) -> Timeline:
    if item_id is None:
        tl.hook = text
        return _commit(tl, {"op": "hook", "text": text})
    it = tl.items[_find(tl, item_id)]
    it.narration, it.narration_audio = text, None
    it.narration_by = "user" if text.strip() else ""        # the person's words are never regenerated
    return _commit(tl, {"op": "narration", "item": item_id, "text": text})


def set_voice(tl: Timeline, item_id: str, voice: str) -> Timeline:
    it = tl.items[_find(tl, item_id)]
    it.voice, it.narration_audio = voice, None
    return _commit(tl, {"op": "voice", "item": item_id, "voice": voice})


def set_audio(tl: Timeline, item_id: str, native_gain: float) -> Timeline:
    it = tl.items[_find(tl, item_id)]
    it.native_gain = max(0.0, min(2.0, native_gain))
    return _commit(tl, {"op": "audio", "item": item_id, "gain": it.native_gain})


def lock(tl: Timeline, item_id: str, locked: bool = True) -> Timeline:
    tl.items[_find(tl, item_id)].locked = locked
    return _commit(tl, {"op": "lock", "item": item_id, "locked": locked})


def relabel_ranks(tl: Timeline) -> Timeline:
    """After a move/remove in a ranked list, rewrite the '#N' prefixes."""
    n = len(tl.items)
    for i, it in enumerate(tl.items):
        rest = it.label.split(" ", 1)[1] if it.label.startswith("#") and " " in it.label else \
            ("" if it.label.startswith("#") else it.label)
        it.label = f"#{n - i}" + (f" {rest}" if rest else "")
    return tl


OPS = {"remove", "move", "replace", "trim", "narration", "hook", "audio", "lock", "voice"}
