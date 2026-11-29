> **Archived (v1). Superseded by `top5/SOP.md`.** Kept for history only. The brightness floor was retired on 2026-11-27: legibility is contrast ≥38 and dark fraction ≤0.72, with no luminance veto, so night scenes are valid.

# Production approach

The channel ships four kinds of video from one shared research pool. Pick first,
label second: what visibly happens decides the format, never the other way round.
There is no content whitelist. The only hard rules are the mechanical ones
(legibility, audio, editorial, no reuse) and the source rules.

## 1. Output types

| Type | Length | Structure | Audio | On-screen | Lane |
|---|---|---|---|---|---|
| **Standalone** | 30–60 s | one continuous take (1–3 shots). Intent → world response. | native only, no narration | at most one intent line in the first 2 s | `gaming-standalone` |
| **Punchline** | 8–15 s | one beat, no setup, cut at the reaction | native only | none | by-product, not a deliverable |
| **Top 5** | 55–70 s | 2–3 s cold open on the #1 payoff, then 5 events, 8–11 s each, #1 last | native under narration | countdown numeral only | `gaming-top5` |
| **Listicle ("5 things")** | 58–75 s | spoken promise over the first item, then 5 demonstrated details | narration + native | item number | `gaming-listicle` |
| **Explainer** | 55–75 s | one system or money topic, 6–8 beats, claim → demo → result | narration + native | labels, arrows, map inset | `gaming-explainer` (to build) |

Nothing gets a title card, checklist, end card, channel bug or watermark.

## 2. Rules per type

**Standalone.** One unbroken take is the default because that is what the
reference set does: 25–62 s, one shot, native audio, caption that states a normal
intention ("I just wanted to pet him"). No fast cutting, no music bed, no
machine requirement for a payoff peak or a settle. It still needs a visible
response, legibility 38/38/0.72, audible native audio, and editorial ≥21.

**Punchline.** Same capture rules, trimmed to the single beat. Kept only as a
free by-product of a standalone source. Never used to pad a lane.

**Top 5.** Five distinct events, no theme requirement, and the five can be five
different kinds of moment. 15–19 s of runtime per item. Cold open repeats the
rank-1 payoff with its own audio. Rank 1 carries the highest editorial score.
No event, URL or hash repeats inside the batch.

**Listicle.** Five demonstrated details. Each item = claim, visible proof,
result. Not five dramatic happenings. Max two items from one creator. One honest
"I didn't know" in the script.

**Explainer.** One topic, 6–8 beats, each beat shows the thing being described
(stars, heat map, price, map pin). Labels and arrows are allowed here because
the format is explanatory; they are not allowed anywhere else.

**All types.** Native game audio is never replaced. Legibility stays at
contrast ≥38, dark ≤0.72 (no brightness floor). Editorial ≥21 with each of the five
scores ≥4. No padding. No GTA V, leaks, concepts, AI footage, silent clips,
compilations or reposts. Publish only on an explicit request.

## 3. Sources

Tier 1 — **creator long-form uploads and VODs** (10–40 min, commentary allowed).
This is the main mine: a single-topic video contains 3–8 usable moments.
Confirmed examples from the user's list: Vadact (24 h swamp), ProScrood (sink the
cruise ship), Sonny Evans (NPCs decide where I go), SubscribeForTacos (7 h
treasure hunt), NextGenPlayz (6-star chase), NomadFiles (play like this),
TmarTn2 (cruise ship), 9x5r8IJy4Fc (Mount Kalaga), PBJrv7NWsMQ (nuclear bunker),
Chaos with Mike (mall).

Tier 2 — **clean primary captures we already hold** on `Y:` (pool batches,
`outputs/pool/*/sources/`). Zero download cost, already verified.

Tier 3 — **X and Reddit direct links** through yt-dlp. Search needs credentials;
direct links work now.

Tier 4 — **Twitch clips** and creator shorts without overlays.

Tier 5 — **reference channels** (GAGA, diesel, JayWayy-style). Structure only.
Their frames all carry captions and logos, so they are never source material.

Excluded even though they rank: compilation channels (`WTF and Funny Moments #6`,
`NPCs Having The Worst Day Ever #2`, `Fails: The Physics Won Again`). They are
edits of other people's captures.

Overlay rule: reject a source with burned-in captions, logos or channel names.
Single exception: the overlay sits entirely outside the action area and the 9:16
crop removes it without losing the event — then it passes visual review.

## 4. Research loop (the slow part, made fast)

1. Metadata pass: duration, views, upload date, channel, live flag. Reject
   compilations, legacy, silent, overlaid.
2. Download a 480p proxy for review; keep the 720p/1080p original only for
   finalists.
3. Long-form: audio RMS peaks + scene-change density give 8–12 candidate windows.
   Never watch a 30-minute VOD end to end.
4. Per window: 6-frame sheet at 10 s spacing. Keep or drop in seconds.
5. Finalist: 2 fps sheet over the whole 30–60 s, then a 0.25 s grid around the
   turn. Machine gates run here only.
6. Write the moment card in plain words ("he carjacks the NPC, the NPC gets out
   and squares up"), then assign bucket and format.

Budget: ~8–12 minutes per long video to reach 1–3 candidates. A finished
standalone costs about 45–60 minutes of work once the moment is chosen.

## 5. Throughput plan

- Downloads: 4 in parallel, proxy first, full res only for finalists.
- One source feeds up to three outputs, but only with different events.
- One render template; preview at 540p, final at 1080×1920.
- Batch the renders; never render one clip at a time.
- Pool cards persist, so a rejected moment is never re-reviewed.

Realistic cadence once the pipeline is warm: **3 standalones or 1 Top 5 + 1
listicle per day**, from 4–6 long-form sources.

## 6. Build order

1. Re-gate standalone (one take, no payoff peak) and listele (demonstrated
   detail). Keep every mechanical floor.
2. Re-score the pool already on disk against the new gates; tag buckets.
3. Ship three standalones from on-disk footage.
4. Ship one Top 5 with five mixed events.
5. Ship one listicle and one explainer.
