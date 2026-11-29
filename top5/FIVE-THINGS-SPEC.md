# FIVE THINGS — measured format specification

Reference creator: JayWayyGaming (`@jaywayygaming`). Everything below was
measured in this workspace from eight live Shorts downloaded on 2026-11-23;
nothing is copied from a description or remembered.

Raw evidence:

- `.render-temp/refs/five-things/meta.json` — the eight video records (id,
  title, views, likes, duration, 360×640).
- `.render-temp/refs/five-things/metrics.json` — duration, cut times, shot
  lengths, audio levels, face/motion vision, Whisper speech segments.
- `.render-temp/refs/five-things/transcripts.txt` — full transcripts per video.
- `.render-temp/refs/five-things/sheets/*-sheet.jpg` — 1.5 s contact sheets.
- `.render-temp/refs/five-things/frame-6.jpg` — caption sample frame.

## 1. The eight references

| id | title | views | likes | length | cuts | median shot |
|---|---|---|---|---|---|---|
| T8FzQ5cW-94 | 5 Things You Didn’t Know About GTA 6 | 12,857,062 | 338,225 | 62.6 s | 13 | 3.48 s |
| u5h2l6SKsCc | 5 Things You Didn’t Know About GTA 6 | 4,415,431 | 107,807 | 66.6 s | 21 | 2.32 s |
| CH1uuheSan8 | 5 Things I Learned TODAY In GTA 6 | 3,161,615 | 65,674 | 64.7 s | 15 | 3.77 s |
| 7yu3-BSOA9A | 5 Things I Didn’t Know About GTA 6 | 2,528,193 | 76,153 | 69.2 s | 11 | 5.39 s |
| nLVR_6MqCB8 | 5 Things I Learned TODAY In GTA 6 | 2,449,436 | 71,483 | 68.7 s | 14 | 3.90 s |
| GfQsQCW0rlk | 5 Things I Didn’t Know In GTA 6 | 1,015,969 | 20,461 | 60.8 s | 9 | 7.28 s |
| L7N0T3n4bYs | 6 Reasons GTA 6 Is The Best Game Ever | 1,142,820 | 25,311 | 62.1 s | 8 | 7.97 s |
| 5hMoIewVSKU | 6 Best Things In GTA 6 (NO SPOILERS) | 395,297 | 11,643 | 66.6 s | 13 | 3.47 s |

Every counter above was read from the live page record. Two of the eight say
"six" in the title and deliver a sixth bonus item; the rest say five.

## 2. Structure

```
0.0 – 3.6/3.9 s   hook: one spoken sentence over the first gameplay shot
3.6 – ~63/69 s    five numbered items, one continuous gameplay run per item
last item         often the longest; sometimes a sixth "bonus" item
end               hard cut to black, no outro, no CTA, no subscribe line
```

Measured totals: **60.8 – 69.2 s** (mean 65.2), **242 – 317 words**,
**37 – 46 words per 10 s**. There is no intro card, no title, no logo, no
checklist, no source label, no progress bar, no end card and no music bed.

## 3. Hook

Measured hook length: **3.6 – 4.0 s** in seven of eight (GfQsQCW0rlk holds the
first item for 19 s because its first "thing" is stated without a number).

All eight start with the same promise, in one of these exact forms:

- “In GTA 6, I won't spoil anything, but here's 5 things I've learned so far.”
- “In GTA 6, I won't spoil anything, but here's five things I've learned in the game.”
- “In GTA 6, I'm not gonna spoil anything, but here's five things I learned in the game.”
- “In GTA 6, I'm not gonna spoil anything, but here's five things that I just learned.”
- “In GTA 6, I'm not gonna spoil anything, but here's five things that I like about the game.”
- “In GTA 6, I'm not gonna spoil anything, but here's five things I learned today.”
- “In GTA 6, I won't spoil anything, but here's my 5 favorite things to do so far.”

Rules that hold across all eight:

1. Start with the literal words **“In GTA 6”**.
2. Promise **five things** (or six when the title says six).
3. Say **no spoilers** with a contraction of “will not” or “am not going to”.
4. Promise things **the speaker learned/found/does**, never facts about the plot.
5. No greeting, no channel name, no “make sure to follow”.

15 – 18 spoken words is the measured band. Our house cold open is only 2 – 3 s,
so the approved short form is **“In GTA 6, five things, no spoilers.”** (7
words). It keeps all three promises and lands inside the native-audio hook.

The hook is the first shot of the video: 2 – 3 s of the first-ranked item’s own
action with the promise spoken over it. Our listicle mix is narration-only, so
the source audio is muted here too (see §7 and §9); there is **no gunshot** and
no fabricated beat — the reference never uses one. When the first item then
plays, its opening seconds repeat that hook shot, which is the one structural
difference from the reference’s single continuous run.

## 4. Items

Order is 1 → 5 (the listicle is the only format that counts up). Measured item
lead-ins vary; all are acceptable:

```
Number 5 is …            Number 2, if you ever …
Number four, you can …   Number three is one of my favorites.
The first one is that …  The second one is if …
Next is …                And number one is …
```

The lead-in is spoken, not printed. There is no “#1” or “NUMBER 3” graphic.

Measured per-item budget (seconds, spoken words):

| video | item 1 | item 2 | item 3 | item 4 | item 5 | bonus |
|---|---|---|---|---|---|---|
| T8FzQ5cW-94 | 11.4 / 42 | 9.0 / 34 | 9.3 / 45 | 9.5 / 38 | 19.8 / 81 | — |
| u5h2l6SKsCc | 10.4 / 48 | 8.0 / 39 | 9.1 / 39 | 18.4 / 84 | 17.0 / 75 | — |
| CH1uuheSan8 | 10.4 / 45 | 15.4 / 67 | 5.6 / 26 | 12.0 / 51 | 17.6 / 83 | — |
| 7yu3-BSOA9A | 10.0 / 48 | 16.6 / 67 | 9.9 / 49 | 9.3 / 49 | 19.6 / 88 | — |
| nLVR_6MqCB8 | 12.2 / 50 | 8.7 / 43 | 8.8 / 34 | 22.2 / 103 | 13.2 / 55 | — |
| GfQsQCW0rlk | 15.2 / 79 | 8.8 / 41 | 15.0 / 76 | 7.8 / 28 | 10.0 / 40 | — |
| L7N0T3n4bYs | 9.8 / 38 | 5.4 / 20 | 5.3 / 23 | 14.3 / 49 | 6.9 / 25 | 16.4 / 69 |
| 5hMoIewVSKU | 15.4 / 60 | 9.4 / 38 | 7.5 / 26 | 6.8 / 21 | 22.5 / 87 | — |

- Median item: **10.0 s, ~45 words**. Range: **5.3 – 22.5 s**, **20 – 103 words**.
- Five seconds is the floor for a punch one-liner; twenty seconds is used when
  the item tells a small story with a setup, a turn and a consequence.
- The last item is usually the longest (10 of 8 videos’ final items are at or
  above the median) and it is where the biggest visual payoff belongs.
- The item’s subject is always **visible while it is described**. No item is
  narrated over unrelated footage.
- The action is not paused for the line: the voice runs across the whole clip,
  including the moment of impact. Our build mutes the game entirely, so the
  narration-only mix never competes with the source creator.

### 4.1 Story shape of an item

Measured transcripts share one shape even when the delivery sounds casual:

```
LESSON      what the viewer learns: the mechanic, setting, tip or system
HOW         the visible method or trigger that makes it work
TURN        but / until / so / instead / luckily
RESULT      what actually changed in the world or for the player
```

Our house correction adds the `lesson` block and its gate. A dramatic moment
with no transferable lesson is not selectable, however strong the footage. The
item must declare `lesson: {kind, learned, how, result}` and a `sync` block so
the action and result phrases are spoken over the frames that show them.

The reference's strongest items also do three things:

- **first person, fallible** — “I didn't know”, “I wasn't even sure”, “I ended up”,
  “it probably doesn't work 100% of the time but it's worked every time so far”;
- **one specific detail** — 90 mph, nine guys, $3,300, a $5,000 bonus, “this
  lady's kitchen sink”, “the safe in the corner”;
- **the world answers back** — the pedestrian holds onto the car, the partner
  escapes and sells the goods, the cops decide not to care.

Rank 5 is the cleanest item; rank 1 is the biggest change or funniest reversal,
gets the longest clip, and carries the clearest consequence. Two references end
with a sixth bonus item instead of an outro; they never summarise.

The full narrative standard, including the story engine for the ranked formats
and the 20-point review, is `top5/STORYTELLING.md`. The gate in §10 enforces the
beats; the review scores them.

## 5. Captions

Measured from `frame-6.jpg` (u5h2l6SKsCc at 6.0 s): the white glyph box sits at
**61.6 – 63.8 % of frame height**, 58 px wide and 14 px tall at 360×640 — i.e.
one very short line, not a subtitle block that grows and wraps.

- Font: Archivo Black, oblique/italic, all caps.
- Size at 1080×1920: **65 px**, cap band 86 px, line top **1160 px**.
- Fill: white. Stroke: heavy black (**12 px** at 1080 width — the reference’s
  stroke is thicker than the glyph, which is what makes it read over any scene).
  Soft shadow `0 7px 10px rgba(0,0,0,.8)`.
- **1 – 2 words** per line (a third only when it is a lowercase connector and
  still inside the 520 px measured width band).
- Each line pops from 85 % scale / grey `#a0a0a0` to full white in 0.14 s, then
  hard-cuts to the next line. No fade, no slide, no background box.
- No captions during silence, no caption over the last 0.2 s, no emoji.

Our renderer already implements exactly this (`app/style_reference.py`); the
listicle must not add any other on-screen element.

## 6. Picture

- **1080×1920, 9:16, full-frame gameplay.** No letterbox, no blurred bars, no
  facecam pane, no split screen.
- The eight sources are 360×640 downloads of native vertical uploads, so the
  reference never crops. Face share is 0.05 – 0.25 of the frame, entirely
  incidental NPC/character faces (median face area ≈ 0.5 % of the frame); there
  is no webcam. **Do not add a streamer split to this format.**
- Median shot **2.3 – 8.0 s**, 8 – 21 cuts per video. Cuts land on the action
  beat, not on the sentence. No transitions, no zoom punches, no flash frames.
- The subject is centred; edges of the frame are allowed to be busy, but the
  thing being described is never half out of frame.

Our source reality: primary captures are 16:9 up to 1080p. A 9:16 export
therefore centre-crops to **608×1080** of a 1080p frame (1.8× upscale). Prefer
1080p sources and never fetch 1440p or 4K: 1080p is the absolute ceiling, because
the delivered clip is at most 60 seconds and is re-encoded anyway. Use
`auto_center` on each item’s payoff window so the crop follows the action rather
than the frame edge.

## 7. Audio

Measured per video: mean **−29.2 … −30.2 dB**, peak **−6.8 … −10.8 dB**, zero
digital-silence frames. This is a live commentary mix: the voice sits on top of
the game at a level where both are always audible. There is **no music bed, no
whoosh, no item-boundary SFX and no ducking to silence**.

Mix rules for our synthetic narration:

Our listicle deliberately diverges: the source audio is **muted** and the export
carries only our narration. The rejected build shipped the streamer's voice; a
narration-only mix makes that impossible by construction.

| span | game audio | narration |
|---|---|---|
| cold open | muted | hook line |
| item | muted | continuous through the item |
| item tail | muted | continuous to the consequence |

The −14 LUFS / 0.72 peak limiter still applies to the finished narration mix. The
creator's voice must never be audible; `audio-review.json` records
`creator_voice_audible: false`.

## 8. Ending

Seven of eight end mid-action with no outro. `L7N0T3n4bYs` and `5hMoIewVSKU`
add a sixth bonus item instead of a sign-off. No “like and subscribe”, no
“follow for part 2”, no end card on screen. The platform description carries
the credits and the synthetic-narration disclosure.

## 9. Deliberate divergences in our build

These are the only differences from the measured reference; each is recorded so
it is a choice, not drift.

1. **Synthetic voice.** Reference is live commentary. Ours is local Kokoro
   `af_heart` at 1.04, about **3.0 words/s** (measured on our published
   listicle: 63 words / 21.1 s of voice). The reference speaks at 3.7 – 4.6
   words/s. Consequence: at our rate, a 60 – 70 s cut carries **about 180 – 210
   words**, not 255. Items therefore run slightly longer in seconds for the same
   word count (≈ 13 s for 40 words instead of ≈ 9 s). We do **not** speed the
   voice up to fake the reference’s density.
2. **16:9 primary sources** cropped to 9:16, as described in §6, instead of the
   reference’s native vertical uploads.
3. **Hook repeats item one.** The reference’s hook is its own continuous shot and
   item one follows without a repeat. We take the 2 – 3 s hook from item one’s
   payoff, so those seconds play twice. Decided by the user on 2026-11-23:
   copy the template, and **no gunshot** — the earlier house gunshot rule was a
   divergence and has been removed from `AGENTS.md`, `house-style.json` and the
   validator.
4. **2 – 3 s hook.** The reference’s 15 – 18-word hook runs 3.6 – 4.0 s. Our
   cold open is capped at 3 s, so the line is shortened to 7 words.
5. **Narration-only mix.** The reference keeps live commentary over the game and
   the creator's voice is the performance. Ours ships synthetic narration with
   the source audio muted. The rejected listicle carried the streamer's voice;
   muting it removes any chance of a creator voice reaching the export.
6. **No facecam, full-frame gameplay.** The reference was already gameplay-only,
   but our primary sources often include a webcam. For this format the facecam
   rectangle is cropped out of the source and the renderer is forced to
   full-frame; a split or an item crop that still contains the cam is refused.

## 10. Build gates (what the pipeline enforces)

Before a five-things episode may render:

- exactly five items, ranks 1–5 in order, five distinct real events;
- every item **8 – 22 s** (settings `listicle_item_seconds`);
- per-item narration starts with its rank numeral (`Number four…`,
  `The fourth one…`), is **at most 110 words**, and is at most **~3.5 words per
  second of item** so the voice fits inside its own clip;
- whole script **at least 150 words** across the five items (reference density
  floor, adjusted for our slower voice);
- **story gate**: every item has a turn, a visible consequence and a personal
  voice (I/you), scores at least 75/100 on the beat rubric, and avoids
  “and then” chains; the script contains at least one honest discovery or
  uncertainty line. `story-review.json` records the per-item evidence. See
  `top5/STORYTELLING.md`;
- total including hook **58 – 75 s**;
- hook: the “In GTA 6 … five things … no spoilers” promise over the first item’s
  own 2 – 3 s action, with no gunshot;
- narration **may** run across the payoff (unlike Top 5 / single);
- **lesson gate**: every item declares `lesson: {kind, learned, how, result}`;
  the kind is mechanic/setting/tip/system, the lesson is transferable and is
  spoken in the item narration. `lesson-review.json` records it;
- **complete-cut gate**: each item is one continuous take with at least **0.6 s**
  of lead-in before the measured onset and **0.8 s** after the measured
  consequence. Never open mid-action or cut on the hit;
- **sync gate**: each item declares `sync: {action:{phrase,at},
  result:{phrase,at}}`; the action phrase is spoken inside the payoff window and
  within 1.0 s of the measured action, and the result phrase is spoken after the
  measured consequence. `sync-audit.json` records it;
- **framing gate**: full-frame gameplay only. A source with an observed facecam
  must be cropped off the cam; `face_crop`/`split` is refused;
- **audio**: source audio muted; the finished export is narration-only and
  `audio-review.json` records `creator_voice_audible: false`;
- `sync-review.json` records, for every item, the action second, what is heard
  and what is visible, and confirms `narration_follows_action: true`;
- no heading, checklist, source label or end card is emitted for
  `format: listicle`.
