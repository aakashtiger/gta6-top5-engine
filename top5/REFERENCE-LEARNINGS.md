# What actually gets views: a measured teardown

Narrative craft — how a clip becomes a story, and the review gate for it — is in
`top5/STORYTELLING.md`.

Observed 2026-11-22. Every counter and measurement below was read or computed in
this workspace; nothing is estimated from memory. Two samples:

- **Catalogue sample:** 44 Shorts and 76 long-form videos with live public
  counters (the user's links plus YouTube search), used for the ceiling table.
- **Mechanics sample:** 24 fresh GTA 6 Shorts (15–90 s) downloaded at 480p and
  measured frame by frame at 3 fps, then transcribed with local Whisper:
  cut count, shot lengths, loudness, silence, face size/position, motion energy,
  words per 10 s and speech coverage. 8 of our own published renders were
  measured on exactly the same axes.

Raw data:

- `.render-temp/refs/shorts-survey.json` — 24 enriched Shorts
- `.render-temp/refs/survey-clips/` — the actual mp4s
- `.render-temp/refs/survey-analysis/metrics.json` — cuts/audio/vision
- `.render-temp/refs/survey-analysis/speech.json` — ASR words/coverage
- `.render-temp/refs/survey-analysis/metrics-ours.json` — our renders

## The ceiling (catalogue sample)

| Views | Length | Title | What is on screen |
|---|---|---|---|
| 8.0M | 8 s | Jason Is Sleeping on the Couch Tonight | One continuous shot. Jason throws a volleyball at Lucia, she drops. Static top caption `I'm sorry Lucia` + crying emoji. Native audio. No branding, no narrator, no cut. |
| 7.5M | 19 s | GTA 6 Was NOT Supposed to Look Like This | Rapid annotated detail reel: red arrows and labels on `No Gun Strap`, `Jason doesn't grab the handle`, `Lucia pulls her phone out`. Floating headline. |
| 6.7M | 21 s | Oblivion Level AI in GTA 6 | One bike-theft NPC scene, word-by-word dialogue captions, payoff crash at 18 s. No narrator. |
| 4.8M | 79 s | Don't miss the TOP GTA 6 MOMENTS... | Countdown compilation with a fixed top banner, a compact 1-5 list, facecam openings, native audio. Our closest structural cousin. |
| 4.2M | 118 s | World's First Stolen Plane in GTA 6 | `World's first` promise, one continuous heist, facecam cutaways. |
| 690k | 44 s | Ranking GTA 6 moments (user example, 3.6k-sub channel, 2 days) | 9 cuts, ~4.5 s per item, permanent `1–5` ranking overlay, header `My first interaction with a dog in GTA 6 😍`, each item named as it appears, opens on the moment, no intro, no end card. |

Next tier, 1–3M: `I Tested FITNESS in GTA 6!`, `5 Things I Learned TODAY In GTA 6`,
`The CREEPIEST Secret in GTA 6`, `FIRST FIGHT IN GTA 6!`,
`GTA 6 NPC Figured Out the Truth`.

## Mechanics of the fresh sample

Mean age 15–139 h at observation (three concept/evergreen clips excluded from the
medians below because they are 550–9000 h old and not replicable gameplay).
All figures below are medians unless a range is shown.

| Archetype | n | Length | Cuts/10 s | Median shot | Words/10 s | Speech coverage | Peak dB |
|---|---|---|---|---|---|---|---|
| **Silent action loop** (beach rampage) | 3 | 39–85 s | 0.13–0.59 | 17–74 s | 0–1.4 | 0–29% | 0.0 |
| **Reaction clip** (streamer + game) | 6 | 51–83 s | 0.20–1.33 | 8–52 s | 5–25 | 46–100% | −5.8…0.0 |
| **Talk/explain** (details, design, mechanic) | 4 | 33–57 s | 0.18–0.90 | 8–57 s | 8.5–22.3 | 62–100% | −2.7…0.0 |
| **Tutorial / how-to** | 4 | 51–77 s | 2.0–2.5 | 2.7–3.7 s | 31.7–33.9 | 99–100% | 0.0 |

Rows that matter:

| Clip | Len | Cuts/10 s | Words/10 s | Speech | Mean dB | Views | Age |
|---|---|---|---|---|---|---|---|
| Killing NPCs on the beach | 39 s | 0.3 | 0 | 0% | −20.2 | 716k | 99 h |
| Vanoss crew first gore reaction | 55 s | 0.7 | 14.5 | 69% | −13.7 | 300k | 95 h |
| This is why GTA 6 took so long (jet ski) | 46 s | 0.2 | 9.1 | 85% | −14.8 | 214k | 97 h |
| INSANE NEW FIGHTING MECHANICS | 57 s | 0.2 | 22.3 | 68% | −30.9 | 160k | 92 h |
| Speed films a road-rage NPC fight | 51 s | 1.0 | 23.1 | 70% | −13.7 | 131k | 87 h |
| Crash physics are insane | 74 s | 0.1 | 0 | 4% | −50.2 | 132k | 99 h |
| xQc fatal car crash | 51 s | 0.2 | 5.0 | 89% | −26.9 | 65k | 99 h |
| First person glitch tutorial | 72 s | 2.4 | 33.9 | 100% | −17.3 | 66k | 57 h |
| How to become a cop | 77 s | 0.1 | 31.7 | 98% | −26.4 | 25k | 73 h |

What the numbers say:

1. **There are only two working audio shapes.** Either near-silent action with
   no talking (`beach`, `crash physics`) or near-continuous talking (46–100% of
   the runtime). Nothing in between gets traction. The winning clips average
   **−17 to −14 dB mean with 0.0 dB peaks** when they are personality-led; the
   quiet ones are quiet because they are game-audio only, not because the mix
   is low.
2. **Cuts are not the lever; beats are.** Raw single moments have 0–2 cuts and
   still hold 40–70 s because something new happens every 2–4 s inside the shot.
   Talking formats cut 2–2.5 times per 10 s to keep a new visual under each
   sentence. Our videos sit at 0.3–1.3 cuts/10 s with 13–37 s shots.
3. **Length is a consequence, not a target.** The catalogue winners range 8–118 s.
   Short videos win when the idea is one punch; long videos win when the promise
   is a list, an experiment or a personality.
4. **Speech density of winners:** reaction 14 words/10 s, explainer 22,
   tutorial 32. Nobody wins at 8–11 words/10 s with music filling the rest.
   Our single clips: 11 words in 3.5 s (31 w/10 s) then 20–40 s of near-silence
   — 15% speech coverage.
5. **The top of the frame is action, not branding.** No measured winner uses a
   permanent top-half facecam/bottom-half gameplay split. Faces are either
   full-frame for a reaction or a small corner tile (median face area 0.3–5% of
   frame). The 79 s countdown is the busiest and still only has a banner plus a
   five-row list.

## Punch taxonomy (what the "punch" actually is)

Counted by hand from the 1 s contact sheets in `.render-temp/frames/*-sheet.jpg`.

| Punch | What lands | Reference example | Punches in clip |
|---|---|---|---|
| **Impact** | a body/object hit the viewer can feel | `beach`: truck clips a group at 2 s, inflatable at 9 s, beach furniture 17–19 s, boardwalk chairs 21–23 s, pedestrian 31 s | ~9 in 39 s (1 per 4 s) |
| **Reversal / karma** | the aggressor's own action punishes them | ohnePixel `bye losers` → the car that passes him pileups into the corner at 7.5 s, debris toward camera | 1 |
| **Discovery** | annotated detail the viewer missed | 19 s detail reel; `GTA 6 Details You Walked Past` | 5–8 reveals |
| **Social / NPC** | an NPC says or does something unhinged | 21 s Oblivion AI dialogue → crash | 1 dialogue + 1 crash |
| **Skill / stunt** | a clean trick or a spectacular fail | jet-ski tow at golden hour; BMX double backflip into trees | 1 |
| **Reaction** | the streamer's face/voice is the payload | xQc fatal crash; Speed road rage | 1 big + micro-reactions |

The reliable formula for a channel without a personality audience is **one
punch, delivered inside 3 s, in ≤20 s of runtime**. `beach` is the only
multi-punch winner and it has no talking at all.

## Our channel, measured on the same axes

| Render | Len | Cuts/10 s | Median shot | Speech coverage | Mean dB | Peak dB |
|---|---|---|---|---|---|---|
| Flirting Top 5 | 73 s | 0.55 | 15.9 s | high (list) | −20.4 | −4.8 |
| Alligator Top 5 | 63 s | 0.96 | 10.5 s | high (list) | −20.6 | −4.8 |
| Glitches | 29 s | 0.69 | 14.5 s | low | −19.2 | −4.9 |
| Bear rescue | 37 s | 0.27 | 36.6 s | low | −19.1 | −4.8 |
| Lunch thief | 29 s | 0.35 | 28.8 s | low | −20.3 | −4.8 |
| Road rage quits | 23 s | 1.30 | 4.9 s | 15% (11 words / 3.5 s) | −20.5 | −4.5 |
| Scooter karma | 47 s | 0.65 | 13.8 s | low | −19.8 | −4.7 |
| Watkins reaction | 32 s | 0.31 | 32.3 s | low | −21.4 | −4.8 |

Differences that matter:

- **Peaks:** ours are normalized to −4.8 dB; the winners hit 0.0 dB. On a phone
  speaker our exports sound ~4 dB softer and flatter at the exact moment of impact.
- **Speech:** our single clips say one line and then go quiet; the winners either
  keep talking or keep hitting.
- **Chrome:** sampled frames (`ours-roadrage.jpg`, `ours-flirting.jpg`) show a
  red-outlined `TOP 5 / GTA 6 …` header across the top ~15%, a five-row checklist,
  a `Clip: creator` pill and a small bottom-right facecam tile. The action is
  dark and squeezed under the overlay. The reference winners give 90–100% of the
  frame to the game.
- **Promise:** our publish titles are categories (`GTA 6 CRAZY MOMENTS`). The
  winners are sentences with a named subject and a stake (`Jason Is Sleeping on
  the Couch Tonight`, `He Said Bye Losers. Then This.`).

## The formats to run

### A. Standalone moment — primary (10–60 s, target 30–60 s)

Channel decision (2026-11-22): the release contract is 10–60 s and the working
target is **30–60 s**, because full events (heists, chases, escalations) need that
room. The measured single-punch winners are 8–25 s, so the target applies only
when the event really has **3+ beats**; a one-beat crash must not be stretched to
30 s just to hit the number.

Contract: 3 s native-audio cold open on the payoff + 7–57 s unbroken body from
the same event. Total 10–60 s. One event, one punch, one promise.

- **0.0–3.0 s** — the punch itself, native audio at full level, one caption line
  naming the promise. No logo, no header, no checklist.
- **3.0–end** — the setup and the punch again, uncut source order. No internal
  cuts, no music, no end card.
- **Overlay budget:** one promise line (top or centre-top, ≤12 words) + a 20 px
  credit. Nothing else.
- **Loudness:** measure the source first; target −14 LUFS integrated, true peak
  −1 dB, and do not compress the impact flat. If the source peaks at −5 dB, the
  export should peak near −1 dB with the transient intact.
- **When the streamer's face is the payload** (rage, scream, reaction), keep the
  face big for the reaction beat; a top/bottom split is acceptable there. For an
  action punch (crash, fall, NPC chaos) keep the gameplay full-frame and shrink
  the cam to a corner tile, otherwise the split wastes half the frame.

### B. Ranked list — variant (25–45 s)

Exactly the user's `ggthTghGXic`: permanent `1–5` list, each item named as it
appears, ~4–6 s per item, 2–2.5 cuts/10 s, native audio, no narrator, one promise
header. Five items, five punches, ordered by strength (strongest first) so the
first 3 s is already a payoff.

### C. Five things I learned — variant (58–75 s)

Keep the listicle contract (five distinct lessons, 2–3 s cold open from rank 1's
own action with the spoken "In GTA 6 ... five things" promise, no heading, no
checklist). Never fabricate a gunshot or any other beat; the cold open is real
footage from the episode.

House correction after the first listicle: a "thing" is a **transferable lesson**,
not a moment. Each item must name a mechanic, setting, tip or system the viewer
could use, show the how, and land the result. The build mutes the source creator
and renders full-frame gameplay only, so a streamer face or voice cannot leak
into the export.

| lesson archetype | what the viewer learns | example shape |
|---|---|---|
| money/system | how a loop earns, saves or costs money | "If you rob the store after 10 pm, the register holds more, so wait." |
| body/stat | how a stat changes with a repeatable action | "Eating at the diner fills the fat bar, so work out before the date." |
| driving/vehicle | how a vehicle or control really behaves | "Tap the handbrake before the corner; holding it spins you." |
| setting/tip | a menu, toggle or location rule | "Turn off the camera shake before the chase; it fixes the aim." |
| consequence/system | a rule the world enforces | "The cops only chase if a witness sees the plate, so park around the block." |

### D. Top 5 — occasional (35–60 s)

Only when five genuinely distinct, strong events exist. Rank by strength, not
theme order. Keep the checklist to the current row + `n/5`. Never force a fifth.

## Concrete recipe for the next 10 uploads

| # | Format | Working title | Source requirement | Length |
|---|---|---|---|---|
| 1 | Standalone | `He Said Bye Losers. Then This.` | ohnePixel pileup, punch at 3 s | 10–12 s |
| 2 | Standalone | `Road Rage Ends Exactly How You Think` | Quin69 crash + mission fail | 9–11 s |
| 3 | Standalone | `She Tried to Cross the Jetty` | Dahlia bridge plunge | 10–12 s |
| 4 | Standalone | `The Barber Shop Mistake` | Ludwig barber → wrecked street | 12–15 s |
| 5 | Ranked list | `Ranking GTA 6 Moments (1–5)` | five strongest events, strongest first | 30–40 s |
| 6 | Five things | `5 Things I Learned in GTA 6 Today` | rank-1 real action; no fabricated beat | 60–70 s |
| 7 | Standalone | `Every NPC in This Game Is Unhinged` | one 8–15 s dialogue punch | 10–14 s |
| 8 | Standalone | `This NPC Fight Escalated Fast` | daylight NPC brawl, readable | 12–18 s |
| 9 | Experiment | `I Tested [X] in GTA 6` | repeatable action with a result | 30–45 s |
| 10 | Standalone | `He Didn't See the Truck` | traffic impact with reaction | 8–12 s |

Publishing rules unchanged: YouTube native `publishAt`, Instagram `queued`,
one video per 2-hour slot, never publish directly, never record a URL that was
not observed.

## What not to copy

- Leak/companion footage and `concept`/`South Park` fakes (two of the highest
  counters in the raw search are exactly this; they are not achievable or honest
  for us).
- Title/content mismatch (`This is why GTA 6 took too long` over a jet-ski clip).
  It works for anonymous clip farms and would damage a channel that wants repeat
  viewers.
- Sexualised club/strip-club clips (several Kai Cenat clips in the fresh sample):
  ad-unsafe and off-brand.
- Reaction videos where the payload is another creator's clip (xQc watching a
  video): our source policy already rejects them.
- Permanent top-half facecam splits for action clips; the measured winners do not
  use them. The five-things listicle never uses them at all.
