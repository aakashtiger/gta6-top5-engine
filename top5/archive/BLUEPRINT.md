> **Archived (v1). Superseded by `top5/SOP.md`.** Kept for history only. The brightness floor was retired on 2026-11-27: legibility is contrast ≥38 and dark fraction ≤0.72, with no luminance veto, so night scenes are valid.

# GTA 6 channel — end-to-end blueprint

One document, everything. Where a number is enforced by code it is marked
`[gate]`; where it is a working target it is `[target]`; where it is still to be
built it is `[planned]`.

---

# 1. What we make

| Type | Length | Shots | Audio | On-screen | Volume |
|---|---|---|---|---|---|
| Standalone | 30–60 s `[gate]` | 1–3 | native only | one intent line, ≤6 words, 0–2 s | 2–3 / day |
| Punchline | 8–15 s | 1 | native only | none | by-product |
| Top 5 | 58–70 s, 90 max `[gate]` | 25–45 | native + narration | countdown numeral | 1 / 2 days |
| Listicle | 58–75 s `[gate]` | 30–45 | narration + native | item numeral | 1 / 2 days |
| Explainer `[planned]` | 55–75 s | 40–60 | narration + native | labels, arrows, map | 1 / 3 days |

Never: title card, checklist, end card, channel bug, watermark, emoji, music bed.

## 1.1 Beat sheets

**Standalone**
```
0.0–1.5  last calm second before the act
1.5–2.0  intent line on screen (our words)
2.0–X    the act, uncut, native audio, no narration
~65%     the world responds
+2–3 s   hold on the response, cut
```

**Punchline** — the single beat, cut at the reaction. No setup.

**Top 5**
```
0.0–2.5  rank-1 payoff, its own audio, numeral
2.5–5.0  "Top 5 GTA 6 <topic> moments."
5.0–…    item 5 → item 1, 10–13 s each
last     rank 1 ends on its consequence
```

**Listicle**
```
0.0–3.0  "In GTA 6, five things…" over item 5's action
3.0–…    5 items, 8–22 s each: claim → proof → result
end      last proof, nothing after
```

**Explainer**
```
0.0–3.0  the claim, over the strongest visual
6–8 beats × 7–9 s: label → demo → result
close    takeaway over the hook visual
```

---

# 2. Non-negotiables

1. No content whitelist. Pick from the footage, then label it.
2. Event uniqueness: no URL, sha256 or event_key twice in a batch or in history `[gate]`.
3. Native game audio always present `[gate]`.
4. Legibility: contrast ≥38, dark fraction ≤0.72 (no brightness floor) `[gate]`.
5. Editorial: five scores, each ≥4, total ≥21 `[gate]`.
6. Audio quality: quiet fraction ≤0.15, median RMS >−30 dB, peak <0.9999,
   mono fold ≥−12 dB `[gate]`.
7. No padded lanes. Four honest items leave the lane blocked.
8. Publish only on an explicit current request `[gate]`.

---

# 3. Research

## 3.1 Scouts, split by source — never by topic

| Scout | Watches | Returns |
|---|---|---|
| 1 | Twitch live | anything interesting, with timestamp |
| 2 | Twitch uploads / VODs / highlights / clips | same |
| 3 | YouTube live | same |
| 4 | YouTube long-form | same |
| 5 | YouTube Shorts | same, plus overlay/narration check |
| 6 | Reddit | same, link-quality check |
| 7 | X | same |
| 8 | Kick / Instagram / TikTok (optional) | same |

A scout has no theme brief. It writes: URL, platform, creator, time (or stream
id), what changes on screen in plain words, sha256 after download, three stills,
audio present, overlay present. Topic is assigned later by the curator.

## 3.2 Curator

- dedupes by sha256 and perceptual hash;
- clusters near-identical events (same crash reposted by five accounts);
- scores each card on the five editorial dimensions;
- allocates to standalone / Top 5 / listele / explainer;
- sends surplus to `reserve` with bucket tags;
- may reject, may never lower a gate.

## 3.3 Source tiers

1. Live streams (`original_stream`, traction-exempt).
2. Long-form creator uploads and VODs, commentary allowed.
3. Own pool on `Y:`.
4. Clean Shorts, re-edited.
5. X/Reddit direct links.
6. Twitch clips.
7. Reference channels — style only, never frames.

## 3.4 Reject list

Compilations, reposts, GTA V, leaks, concepts, AI footage, silent clips,
<360p, burned-in captions/logos/watermarks, added narration or music over the
game audio.

Overlay exception: the overlay sits fully outside the action area and the 9:16
crop removes it without losing the event; visual review must show the crop.

Shorts rule: game audio + streamer's own live voice is fine. A narrator or a
music track means it is an edit → reject. Re-editing must change entry point,
trim, pacing, framing and opening; the same cut with a new title is a repost.

## 3.5 Quotas

- five distinct events per Top 5/listicle; one per standalone;
- no cap on how many outputs one source feeds — only on repeating an event;
- max two items from one creator in a listele; single-subject is the exception;
- no lane is padded.

---

# 4. Review method

**Pass 1 — metadata (5 s).** Kill compilations, legacy, silent, overlaid.

**Pass 2 — windows (2–3 min).** Two signals only:
- *motion energy* — 2 fps frame difference, smoothed to 1 s (primary);
- *audio RMS* — 0.5 s windows, optional when there is no commentary.
Scene changes are **not** a finder: unedited gameplay has none, and a high cut
rate means the upload is an edit. Top 8–12 windows of ±10 s.

**Pass 3 — contact sheet (1 min/window).** 6 frames at 10 s spacing, 200 px
tiles. Keep/drop, write the event in plain words.

**Pass 4 — finalist (3–5 min).** 2 fps over 30–60 s, 0.25 s grid around the
turn. Machine gates run here only.

A 3-hour stream is cut into 20-minute blocks; only blocks with two peaks open.
Budget 8–12 min per long source → 1–3 candidates.

---

# 5. Moment card and score

Card: `event.type` (free text), onset, action, world response, `payoff_window`,
`cuts`, `visual_observation`, `story` (claim/setup/turn/consequence),
`quality.scores`, bucket, `event_key`.

Score = surprise + novelty + clarity + payoff + crop readability, 0–5 each.
Eligible at each ≥4 and total ≥21. Rank 1 = highest score; ties break on payoff,
then surprise, then earlier publication. Each score carries one line of evidence.

---

# 6. Allocation and backlog

`pool plan --outputs standalone,listicle,top5` assigns distinct events.
Surplus stays in the pool as `reserve`; the next video pulls it first. A plan is
not a build.

---

# 7. How each format is identified

**Standalone** — one unbroken 30–60 s arc: normal intention → visible world
response, works with no narration and no captions, intelligible native audio.
If it needs a sentence to make sense, it is a listele item.

**Top 5** — five events that each stand alone in 8–13 s with a visible
consequence, at least three different kinds of moment, five different events.
If item five would be filler, block the lane.

**Listele** — five claims provable in one shot (detail, reaction, trick, place,
price), 8–22 s each, proof on screen while the line is spoken, no repeated
mechanic. Needs two clips to prove → explainer beat.

**Explainer** — a topic that cannot be shown in one shot: a system, a money
method, a wanted mechanic. 6–8 ordered demonstrations plus a takeaway.

---

# 8. Script

## 8.1 Shape by format

- **Top 5:** 225–280 words. Opening line exactly "Top 5 GTA 6 <topic> moments."
  Each item: numeral, setup, turn, consequence. Rank 1 last.
- **Listele:** ≥150 words `[gate]`, 3.5 words/s. Promise over item 5's action,
  then five claims. One honest discovery marker ("I didn't know", "turns out").
- **Explainer:** 250–305 words at 240–265 wpm. Claim, six to eight beats,
  takeaway.
- **Standalone:** zero narration.

## 8.2 Rules

First person, present tense, concrete nouns, one idea per sentence. No "and
then" — but / so / until / instead. No claim that is not visible (payoff audit).
No stock gunshot, no added music. Numerals spoken to match rank `[gate]`.

## 8.3 Discovery framing

"5 Things I Learned" and "5 Things You Didn't Know" are both valid titles; the
gate needs one discovery marker in the whole script, not one per item.

---

# 9. Narration and audio

- Local TTS: Kokoro ONNX, voice `af_heart`, speed 1.04, no cloud calls.
- Chain: highpass 160 Hz, −5 dB at 350 Hz, +3 dB presence at 3 kHz,
  loudnorm to −13 LUFS.
- Native mix: source bed −14 LUFS; intro gain 0.12, payoff 0.95, listele bed
  0.55 under the voice.
- Voice sits 3–4 dB above the bed. Export limiter 0.72.
- Word-level captions: 1–2 words per chunk, ≤11 chars, Archivo Black 65 px,
  white with 12 px black stroke, y=1160, 0.14 s pop, hard cut out.

---

# 10. Picture

1080×1920. Cam split: top y=300 h=660, gameplay y=960 h=960. Gameplay-only:
full frame `cover`, crop focus 0–100 measured, not guessed.

The measurement note (`REFERENCE-LEARNINGS.md`) says no measured winner uses a
permanent top-half split; faces are full-frame or a corner tile. The split stays
because it is the user's explicit preference, not because the data supports it.

---

# 11. Render

H.264 high, CRF 18–20, 30/60 fps, AAC 192 kbps, `+faststart`. Preview 540p,
final 1080p, same timeline. Batch renders, never one at a time.

---

# 12. Gates

| Gate | Threshold |
|---|---|
| Source policy | allowed provenance, no compilation/repost, GTA 6 verified from frames |
| Freshness | uploads 3–24 h; streams exempt |
| Traction | measured counters for uploads only |
| Distinct | event_key unique in batch + history; a source may supply a new event |
| Creator cap | 2 per creator per listele |
| Legibility | 38 / 38 / 0.72 |
| Happening | action 0.2–5 s, tail ≥0.35 s, state change ≥4 (event formats) `[planned relax for demo items]` |
| Payoff | peak inside cut, tolerance 0.75 s, ≥45% of window |
| Editorial | each ≥4, total ≥21 |
| Audio | ≤0.15 quiet, >−30 dB median, peak <0.9999, mono ≥−12 dB |
| Story | claim + visible proof + result (listele/explainer); turn + consequence (Top 5); peak ordering |
| Narration | words, timing, numeral match |
| Framing | measured crop; split only when a facecam was observed |
| Critic | whole edit re-checked on the exact export; failures logged |
| Review | export sha match + observation + payoff observation |
| Publish | explicit request + verified account |

---

# 13. Export and review

Preview → watch with sound → review file (`export_sha256`, `passed`,
`observation`, `payoff_observation`) → final render → re-hash → audio report on
the export → copy to `outputs/deliverables/GTA6-<Format>-<Slug>-<date>.mp4`.
State stays `ready`.

---

# 14. Publishing and scheduling

`settings.json`: `release_gap_minutes: 120`, `schedule_only: true`.
One video every two hours; the scheduler refuses a slot inside the gap.

```
python top5.py social youtube-upload --episode EP --privacy public --authorized
python top5.py social schedule --batch B --clip C --at 2026-11-25T20:00:00+05:30 --platform both
python top5.py social run-due
python top5.py social schedule-status
```

Instagram ingests by public URL (`instagram-publish --video-url`). Account must
be `@AAKASHTIGER` / `aakashtiger10`. Receipt and real permalink only after the
platform returns an id. No credentials → no upload.

---

# 15. Analytics and learning

Samples append-only in `data/social-performance.json` at **+24 h, +72 h, +7 d**.
Fields: views, average view duration, average view %, likes, comments, shares,
subs. A metric the platform did not return stays absent, never zero.

Derived: hold at 3 s, views/hour, outlier multiple vs channel median. Written
retro per video: which item held, where drop-off happened, hook or payoff
failure, which bucket over-performed. Retros change weights, never thresholds.

---

# 16. Capacity

| Stage | Cost |
|---|---|
| Shortlist 20 links | 10 min |
| Download | 3–8 min, 4 parallel |
| Long-source review | 10 min |
| Finalist + card | 8 min |
| Script | 10 min |
| Build + render | 6–12 min |
| QA | 6 min |
| Standalone end-to-end | 45–60 min |

Warm cadence: 3 standalones/day, or 1 Top 5 + 1 listele/day, from 4–6 sources.

---

# 17. Failure modes

No clean source → skip. Four events → lane stays blocked. Quiet audio → reject,
do not lift. Invisible response → reject. Source hash changed → re-inspect.
Render check fails → fix inputs, never the review. Missing credentials → say so,
do not fake a publish. Every failed gate is appended to `data/failure-log.jsonl`;
the same normalised failure twice is a recurrence and means the process, not the
renderer, must change. Retries stop at 2 clip rebuilds and 2 export rebuilds.

---

# 18. Folders and naming

```
outputs/pool/<yyyymmdd-hhmm>-<batch>/
  pool.json, plan.json, sources/<id>/source-av.mp4, evidence/<id>/
outputs/clips/<yyyymmdd>-standalone-<slug>/videos/<clip>/project/short.mp4
outputs/top5/<yyyymmdd-hhmmss>-<id>-<theme>/project/short.mp4
outputs/deliverables/GTA6-<Format>-<Slug>-<date>.mp4
data/social-performance.json, data/history
```

---

# 19. Implemented in this pass

1. Standalone re-gated to visible response with optional narration; 30–60 s floor.
2. Listele re-gated to claim → visible proof → result.
3. `gaming-explainer` active format on the continuous engine, claim/proof/result gate.
4. `app/critic.py` whole-edit critic, `app/failures.py` ledger, bounded retries.
5. Dashboard (`app/dashboard.py`, Studio button) for pools/formats/critics/queue.
6. Regression tests for the ten-second scrap, stale crop, narration overlap,
   overlay source, duplicate event, retry bounds and recurrence.

Still open: platform scouts merge and a larger clean pool for listele/explainer
supply. No threshold was lowered to fake either lane.
