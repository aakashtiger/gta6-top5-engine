> **Archived (v1). Superseded by `top5/SOP.md`.** Kept for history only. The brightness floor was retired on 2026-11-27: legibility is contrast ≥38 and dark fraction ≤0.72, with no luminance veto, so night scenes are valid.

# End-to-end playbook

Version 1. Every number here is either read from the workspace config or marked
`[planned]`, meaning it is a change I still have to make in the gates.

---

## 0. What we make

| Type | File | Length | Shots | Audio | On-screen |
|---|---|---|---|---|---|
| Standalone | `gaming-standalone` | 30–60 s (target 38–50) | 1, max 3 | native only | one intent line, ≤6 words, 0–2 s |
| Punchline | by-product | 8–15 s | 1 | native only | none |
| Top 5 | `gaming-top5` | 58–70 s | 30–45 | native + narration | countdown numeral |
| Listicle | `gaming-listicle` | 58–75 s | 30–45 | narration + native | item numeral |
| Explainer | `gaming-explainer` `[planned]` | 55–75 s | 40–60 | narration + native | labels, arrows, map inset |

No title cards, checklists, end cards, channel bugs, watermarks or emoji.

---

## 1. Inventory before touching the internet

1. `outputs/pool/*/pool.json` — already inspected cards, with source files on `Y:`.
2. `outputs/clips/*` and `outputs/top5/*` — prior exports, use for style and for
   the "already used" list (URL, hash, event_key).
3. `data/history` — everything published, so nothing repeats.
4. Disk: videos live on `Y:` only. C: holds caches and must stay above 5 GB.

Rule: re-score the inventory against the current gates before downloading
anything new. Free candidates first.

---

## 2. Source discovery

### 2.1 Tiers

| Tier | What | Where | Cost |
|---|---|---|---|
| 1 | Live streams, current or just ended | Twitch live/replay, YouTube live, Kick | download of the VOD segment |
| 2 | Creator long-form, commentary allowed | YouTube watch pages 10–40 min, Twitch VODs | download |
| 3 | Own pool | `outputs/pool/*` | zero |
| 4 | Clean creator shorts, re-edited | shorts with no overlay and no added narration | download |
| 5 | X / Reddit direct links | yt-dlp | download |
| 6 | Twitch clips | twitch.tv | download |
| 7 | Reference channels | GAGA, diesel, JayWayy | never source, style only |

Live streams are first-class, not an afterthought: they are the only place the
rawest behaviour happens before anyone edits it. `original_stream` provenance is
traction-exempt, so no view floor applies. Record stream id, channel, stream
start time and the UTC offset of capture. Capture the segment within 24 h on
Twitch before the VOD expires.

Clean shorts are re-edit material, not reposts: allowed only if there is **no
overlay of any kind** and **no narration track on top of the game audio**. The
streamer's own live voice is acceptable. A pre-recorded voiceover, a music bed,
a caption bar or a logo disqualifies the source. Re-editing must change the
entry point, the trim, the pacing and the framing, and must add our own opening
and captions; the same cut with a new title is a repost and is rejected.

### 2.2 Reject before download

- third-party compilations, reposts, "funny moments #6" channels;
- GTA V / legacy footage, leaks, concepts, AI-generated, trailers;
- silent sources, sources under 360p, overlaid sources (see 2.4);
- sources older than the window unless it is a live VOD (`original_stream`).

### 2.3 What to look for inside a long video

The eleven that worked in the sample: 24-hour challenge, "can you sink X",
"NPCs decide where I go", 7-hour treasure hunt, 6-star chase, mountain
exploration, secret bunker, cruise ship, mall rampage, "play like this",
wanted-system testing. Each is a container for 3–8 moments.

Concrete search strings, none of them exclusive:
`GTA 6 <system> test`, `GTA 6 I tried`, `GTA 6 can you`, `GTA 6 NPC reacted`,
`GTA 6 secret`, `GTA 6 money method`, `GTA 6 24 hours`, `GTA 6 first time`,
`GTA 6 wanted level`, `GTA 6 detail`, `GTA 6 physics test`.

### 2.4 Overlay rule

Reject burned-in captions, logos, channel names, watermarks. Single exception:
the overlay sits entirely outside the action area and the 9:16 crop removes it
without losing the event; then it must pass visual review with the crop shown.

Audio rule for shorts: game audio plus the streamer's own live voice is fine. An
added narrator or a music track is not: it means the clip is an edit, not a
capture, and it is rejected.

### 2.5 Quotas per batch

- min 1 source per output, max 2 from one creator per listele;
- no URL, hash or event_key may appear twice in a batch or in history;
- five distinct events for a Top 5/listicle, one event for a standalone;
- never pad: a lane with four honest items stays blocked.

---

## 3. Intake and verification

For each source:

1. `pool fetch` → 1080p/720p MP4 + `source.json` (url, platform, creator,
   published_at, duration, sha256, metrics observed at a timestamp).
2. Hash the file; store the hash. Any later change invalidates inspection.
3. Frame-verify GTA 6: HUD, characters, map, vehicles. Never trust the title.
4. Record provenance: `original_stream`, `creator_affiliated_highlight`,
   `original_gameplay`. Streams are traction-exempt; uploads are not.
5. Record creator/performer. `UNKNOWN` blocks selection.
6. Record reuse basis: which reference shape inspired it, and what we changed.
7. Audio probe: must have an audio stream, not silent.

Evidence stored per source: `sources/<id>/source-av.mp4`, `source.json`,
`evidence/<id>/frames.jpg`, `inspection.json`, `speech.json`.

---

## 4. Review ladder

Never watch a 30-minute VOD. Four passes, each cheap:

**Pass 1 — metadata (5 s).** Duration, views, date, channel, live flag, title.
Reject compilations and obviously wrong footage.

**Pass 2 — candidate windows (2–3 min).** Two signals, both visual-first, because
this is gameplay, not a film:

1. *Motion energy* — sampled at 2 fps, the mean absolute difference between
   consecutive downscaled greyscale frames, smoothed to 1 s. This is the primary
   finder: punches, crashes, crowds, chases, ragdolls, anything that moves
   differently from the baseline.
2. *Audio RMS* — 0.5 s windows, optionally with speech coverage. Finds shouting,
   laughter and gunfire. Optional when the clip has no commentary.

Scene-change counts are **not** used to find action. Unedited gameplay has no
scene changes; a high cut rate means the upload is an edit or a compilation, so
scene density is used at intake to *reject* edited sources, not to find moments.

**Pass 3 — contact sheet (1 min per window).** 6 frames at 10 s spacing, 200 px
wide, tiled. Keep/drop in seconds. This is where the actual pick happens:
write what changes on screen in plain words.

**Pass 4 — finalist (3–5 min).** 2 fps over the 30–60 s, then a 0.25 s grid
around the turn. Machine gates run only here.

Budget: 8–12 min per long video → 1–3 candidates. A 3-hour stream is cut into
20-minute blocks first, and only blocks with two or more signal peaks are opened.

---

## 5. Moment card

Every candidate gets one card, written in plain words before any label:

- `event.type` — free text ("carjack", "gator turns", "wanted stars go red");
- `event.onset` — the normal state before;
- `event.action` — what the player does;
- `event.consequence` — what the world does back;
- `payoff_window` — seconds inside the edited clip where the response lands;
- `cuts` — source in/out pairs;
- `visual_observation` — what I actually saw, not what the title says;
- `story` — claim / setup / turn / consequence (for narrated formats);
- `quality.scores` — surprise, novelty, clarity, payoff, crop_readability, 0–5;
- `bucket` — one of the 13 research buckets (label, never a filter);
- `event_key` — stable id for the event, not the URL.

Banned labels (padding, not topics): idle, menu, walk, park, bump, ordinary
drive, smoke, drift.

---

## 6. Lane allocation

`pool plan --outputs standalone,listicle,top5` assigns distinct events.

There is no cap on how many outputs one source can feed. A 40-minute stream can
supply two Top 5 items, three listele items, a standalone and an explainer, as
long as every output uses a different event key. What is capped is repetition of
the *event*, never the source. The per-episode creator cap (max two items from
one creator in a listele) stays, because five items from one person reads as a
channel clip dump; a single-subject listele is the documented exception.

A plan is not a build: every gate below still runs.

## 6b. How each format is identified

**Standalone** — one unbroken arc of 30–60 s that (a) starts with a normal
intention, (b) contains a visible response from the world, (c) still works with
no narration and no captions, and (d) has intelligible native audio. If the
clip needs a sentence to make sense, it is not a standalone; it is a listele
item.

**Top 5** — five events that each stand alone in 8–13 s, each with a visible
consequence, coming from at least three different kinds of moment (not five
crashes), from five different source events. If the fifth item would be filler,
the lane stays blocked.

**Listele** — five *claims that can be proven in one shot*: a detail, a system
reaction, a trick, a place, a price. Each item is 8–22 s, the proof is on screen
while the line is spoken, and the five do not repeat the same mechanic. A claim
that needs two separate clips to demonstrate is an explainer beat, not a
listele item.

**Explainer** — one topic that *cannot* be shown in one shot: a system, a money
method, a wanted-level mechanic. It needs 6–8 ordered beats, each a small
demonstration, and a takeaway that changes how the viewer plays.

## 6c. Ranking

Rank 1 carries the highest editorial score, which is why it opens the cold open
and closes the countdown. The score is the sum of five 0–5 dimensions —
surprise, novelty, clarity, payoff, crop readability — so it maxes at 25. A
moment is eligible only if every dimension is at least 4 and the total is at
least 21. Ties break on payoff, then surprise, then earlier publication. The
score is written with a one-line justification per dimension; a number without
evidence is not a score.

---

## 7. Format recipes

### 7.1 Standalone — 30–60 s

```
0.0–1.5   pre-roll: the last calm second before the intent
1.5–2.0   intent line on screen (≤6 words, our own words)
2.0–X     the attempt, uncut, native audio, no narration
~65%      the world's response (payoff peak inside the cut)
+2–3 s    hold on the response
tail      end on the response, 0.3 s of black is not needed
```

One take. No music. No zoom punches. If the take is 40 s, ship 40 s.
If the response is silent (an NPC just stares), that is still a response and
it is the reason the clip works.

### 7.2 Punchline — 8–15 s

Cut at the reaction. No setup, no caption, no narration. Only produced when a
longer take contains a self-contained 10 s beat; never padded into a standalone.

### 7.3 Top 5 — 58–70 s

```
0.0–2.5   cold open: rank-1 payoff with its own audio, numeral on screen
2.5–5.0   spoken promise: "Top 5 GTA 6 <topic> moments."
5.0–...   item 5 → item 1, 10–13 s each
          each item: 1 line of setup, the action, the consequence
last      rank 1 ends on its consequence, no outro card
```

Five events of five different kinds are allowed. Rank 1 = highest editorial
score. Narration 245–265 wpm, one voice, one discovery in the script.

### 7.4 Listicle — 58–75 s

```
0.0–3.0   spoken "In GTA 6, five things..." over item 5's own action
3.0–...   5 items, 8–22 s each, numeral on screen
each      claim → visible proof → result, in the same shot
end       last item's proof, nothing after
```

≥150 words across the five items at 3.5 words/s. Max two items per creator.
One honest "I didn't know". Story gate: turn + consequence + personal voice.

### 7.5 Explainer — 55–75 s `[planned]`

```
0.0–3.0   the claim, over the strongest visual
3.0–60    six to eight beats, 7–9 s each: label → demo → result
60–70     the takeaway, over the same visual as the hook
```

240–265 wpm, 250–305 words. Labels and arrows allowed here only. One topic per
video (wanted system, a money method, a mechanic). Every beat must show the
thing being described.

---

## 8. Script rules

- One voice, first person, present tense.
- Numbers spoken as words where the numeral is in the caption.
- No "and then"; use but/so/until/instead.
- No fabricated claims: every consequence named in narration must be visible.
- No gunshot/stock SFX. No music unless it is the game's own radio.
- Captions are word-level, 1–3 words per line, bottom third, above the platform
  UI (keep 320 px clear at the bottom, 120 px on the right).

---

## 9. Build and render

- Canvas 1080×1920, 30 or 60 fps, H.264 high, CRF 18–20, AAC 192 kbps,
  `+faststart`.
- Facecam split: cam top at y=300, height 660; gameplay bottom at y=960,
  height 960. Gameplay-only: full frame, `cover`, focus 0–100.
- Captions rendered as ASS, burned in; no subtitle track.
- Native audio normalized to about −14 LUFS integrated, true peak −1 dBTP;
  narration sits 3–4 dB above the bed.
- Preview at 540p, final at 1080p. Same timeline; only the scale changes.

Renders are batched; never render one clip at a time.

---

## 10. Gates

| Gate | Check | Threshold / evidence |
|---|---|---|
| Source policy | provenance, no compilations/reposts, GTA 6 only | allowed provenance list |
| Freshness | upload published inside window | 3–24 h, streams exempt from traction |
| Traction | measured counters at a recorded time | uploads only |
| Distinct events | URL, sha256, event_key unique | batch + history |
| Creator cap | max 2 per creator | listele |
| Legibility | contrast, dark fraction | ≥38 / ≤0.72 (no brightness floor) |
| Happening | onset → action → consequence, settle | action 0.2–5 s, tail ≥0.35 s, state change ≥4 |
| Payoff | peak inside cut | peak tolerance 0.75 s, ≥45% of window |
| Editorial | five scores | each ≥4, total ≥21 |
| Audio | quiet fraction, median RMS, peak, mono | ≤0.15, >−30 dB, <0.9999, ≥−12 dB |
| Story | turn + consequence + personal voice | listele; peak ordering for Top 5 |
| Narration | words, timing, numeral match | listele ≥150 words, 3.5 w/s |
| Framing | cam split / full frame | measured crop, not guessed |
| Export review | sha match, observation, payoff observation | review file |
| Publish | user request + account identity | YouTube @AAKASHTIGER, IG aakashtiger10 |

`[planned]` Standalone and listele: replace "visible happening with payoff peak"
with "visible response" for demo/immersion items; keep legibility, audio,
editorial, freshness, distinctness and review.

---

## 11. Review and export

1. Preview build → watch at 540p with sound.
2. Review file: `export_sha256`, `passed`, `observation`, `payoff_observation`.
3. Final render → re-hash → audio report on the export.
4. Copy to `outputs/deliverables/GTA6-<Type>-<Slug>-<date>.mp4`.
5. Leave `state: ready`. Publication only on an explicit request.

---

## 12. Publishing

Only with a current request. Verify account identity first, never bypass a
failed check, record the real permalink after observing success. One post per
platform per output. No scheduling without the same request.

---

## 13. Feedback loop

At +24 h, +72 h and +7 d record views, retention proxy (average view duration if available),
likes/comments, and which item held. Feed back into: which bucket, which hook
shape, which length. Never rewrite a threshold to explain a flop.

---

## 14. Time budget

| Stage | Per item | Parallelism |
|---|---|---|
| Metadata + shortlist | 10 min per 20 links | 1 |
| Download | 3–8 min | 4 workers |
| Pass 2–3 review | 10 min per long video | 1 |
| Finalist review + card | 8 min | 1 |
| Script | 10 min | 1 |
| Build + render | 6–12 min | queue |
| QA + review | 6 min | 1 |
| **Standalone, end to end** | **45–60 min** | |

Warm cadence: 3 standalones/day, or 1 Top 5 + 1 listele/day, from 4–6 sources.

---

## 15. Failure modes

| Failure | Response |
|---|---|
| No clean source | skip; never crop a logo into frame |
| Four events only | lane stays blocked, publish nothing |
| Audio too quiet | reject source; do not lift gain past the gate |
| Response not visible | reject; the narration cannot carry it |
| Source changed after review | re-inspect; hash mismatch is fatal |
| Render check fails | fix inputs, rebuild preview; never edit the review |

---

## 16. Naming

- Pool: `outputs/pool/<yyyymmdd-hhmm>-<batch>/`
- Standalone batch: `outputs/clips/<yyyymmdd>-standalone-<slug>/`
- Top 5: `outputs/top5/<yyyymmdd-hhmmss>-<id>-<theme>/`
- Clip id: lowercase, `[a-z0-9_-]`, ≤70 chars, describes the event.
- Deliverable: `GTA6-<Format>-<Slug>-<yyyy-mm-dd>.mp4`.

---

## 17. Command cheat sheet

```powershell
# research pool
python top5.py pool new BATCH --request "five mixed GTA 6 moments"
python top5.py pool fetch BATCH --file links.txt --platform youtube --workers 4
python top5.py pool inspect BATCH --all
python top5.py pool tag BATCH --id ID --event-type carjack --onset approach `
    --action opens-door --consequence npc-fights-back --payoff 4 9 --cuts 12 21
python top5.py pool plan BATCH --outputs standalone,listicle,top5

# standalone
python top5.py clips new BATCH --request "one moment" --single
python top5.py clips fetch BATCH --url URL --platform youtube
python top5.py clips inspect BATCH --source ID
python top5.py clips validate BATCH --clip CLIP
python top5.py clips build BATCH --clip CLIP --preview
python top5.py clips render BATCH --clip CLIP
python top5.py clips review BATCH --clip CLIP --file review.json

# Top 5 / listele
python top5.py new --theme crazy            # or --theme five-things
python top5.py fetch EP --url URL --platform youtube
python top5.py inspect EP --source ID --start 12 --end 40
python top5.py validate EP
python top5.py build EP
python top5.py review EP --file review.json
```

---

## 18. Research agents

Scouts are split by **source**, never by topic. Each one watches only its own
platform and returns anything that looks like a moment — no theme filter, no
allowed list.

| Scout | Watches |
|---|---|
| 1 | Twitch live streams |
| 2 | Twitch uploads, VODs, highlights, clips |
| 3 | YouTube live streams |
| 4 | YouTube long-form uploads |
| 5 | YouTube Shorts |
| 6 | Reddit |
| 7 | X |
| 8 (optional) | Kick, Instagram, TikTok |

Each returns, per candidate: URL, platform, creator, timestamp (or stream id),
event in plain words, sha256 after download, three stills, native audio check,
overlay check. No bucket is required at this stage — the curator assigns it.

A **curator** agent merges every JSON, drops duplicates by sha256 and perceptual
hash, clusters near-identical events, scores each card on the five dimensions,
and allocates: standalone queue, Top 5 pool, listele pool, explainer pool.
Surplus goes to a **reserve** with tags and is pulled first next round.

The curator cannot lower a gate; it can only say "not enough".

## 19. Release cadence

`settings.json` sets `release_gap_minutes: 120` and `schedule_only: true`.
Videos go out **one every two hours**, the next slot being at least two hours
after the previous one; `publish_schedule.py` refuses a slot inside the gap.
That is a publishing rule, not a measurement rule.

## 19. Publishing

Code already exists and is deliberately narrow:

- `python top5.py social youtube-upload --episode EP --privacy public --authorized`
  (or `--batch B --clip C`), optional `--publish-at` for a scheduled slot;
- `python top5.py social instagram-publish --batch B --clip C --video-url URL --authorized`
  because Instagram ingests by URL;
- `python top5.py social schedule --batch B --clip C --at ISO --platform both`
  queues the next two-hour slot; `run-due` publishes Instagram slots;
- `schedule-status` shows the queue and worker heartbeat.

Hard rules: the export must be `ready` and byte-identical to the reviewed file;
`publication_authorization.requested_by` must be `user`; the account must be
`@AAKASHTIGER` on YouTube and `aakashtiger10` on Instagram; a receipt with the
real permalink is written only after the platform returns an id. No credentials
means no upload, and I will say so rather than fake it.

## 20. Post-publish review

Samples are append-only in `data/social-performance.json`:

- `social sample --batch B --clip C --start 2026-11-24 --end 2026-11-26` pulls
  YouTube Analytics; `social report` prints the comparison.

Take samples at **+24 h, +72 h and +7 d**. Never at +2 h: with a two-hour
release cadence that sample lands on top of the next upload and measures
nothing. Record views, average view duration,
average view percentage, likes, comments, shares, subscribers gained. Derive
the metrics that actually mean something: hold at 3 s, views per hour, outlier
multiple against the channel median. A counter the platform did not return stays
absent, never zero.

Then a written retro: which item held, where the drop-off is, whether the hook
or the payoff failed, which bucket over-performed. That retro changes the
*weights* (which buckets and hook shapes we chase) and never the thresholds.

## 21. What came from the reference repos

Adopted, reimplemented in `app/editorial/` and `app/formats/`:

- pacing/beat sheet and hook scoring (advisory, never a gate);
- packaging lint (125-character preview, hashtags, title length, disclosure);
- creator-relative outlier ranking (needs ≥4 posts for a median);
- metric vocabulary instead of raw views;
- the category + format registry split.

Vendored: `reddit-universal-scraper` for Reddit discovery, OAuth-gated.

Rejected: installing the cross-posting stacks (Postiz, Upload-Post, OpenPost,
Cogsend, Brightbean, Crossposter). They add third-party accounts and tokens to
solve scheduling we already own in `app/social/`, and none of them know our
review receipt or provenance rules.
