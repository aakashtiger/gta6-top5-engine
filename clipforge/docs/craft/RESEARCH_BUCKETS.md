# Research buckets (working taxonomy)

The 21 entries in `top5/settings.json` are **episode themes**: they choose the title,
the spoken promise and the script. They are not a whitelist of things that can happen
in a clip. This file is the research taxonomy used while watching footage, so a moment
can be picked in real time and then assigned to the theme that fits it.

## 13 usable buckets

| # | Bucket | What qualifies | Format fit |
|---|--------|----------------|------------|
| 1 | NPC / social chaos | an NPC says or does something unhinged, or two characters collide socially | Top 5, listicle, standalone |
| 2 | Impact / crash | a vehicle, bike or plane hits something with a visible consequence | Top 5, standalone |
| 3 | Karma / reversal | an action is immediately punished or flipped by an ironic consequence | Top 5, listicle |
| 4 | Fights | a brawl or takedown with a clear winner and visible aftermath | Top 5, standalone |
| 5 | Heist | a mission-style robbery with a turn and an escape | Top 5 (40–60 s only) |
| 6 | Skill / stunt | a deliberate trick, jump, drift chain or near-miss that lands | Top 5, standalone |
| 7 | Reaction | the streamer's face/voice is the payload | standalone |
| 8 | Police / cops | wanted-level escalation, pursuit, bust or narrow escape | Top 5, standalone |
| 9 | Discovery / details | a reproducible visual detail or system behaviour; needs a label/arrow | listicle only |
| 10 | Ocean | boats, jetty, sharks, water stunts — a setting, not a genre | Top 5 when an event happens in it |
| 11 | How to get money | an explainer of a repeatable money method | listicle only (narrated) |
| 12 | Glitches | a physics or AI break that *resolves on screen*; a freeze/crash is not content | Top 5, standalone |
| 13 | Characters / story | a mission or character beat with a turn and a consequence | Top 5, standalone |

## 5 additions

| # | Bucket | What qualifies |
|---|--------|----------------|
| 14 | Mission gone wrong | a planned mission fails or escalates; natural 30–60 s |
| 15 | Wanted-level escalation | 1 star → 5 star, with the response visible |
| 16 | First time | first heist, first arrest, first crash — novelty is the hook |
| 17 | Experiment | "I tested X in GTA 6" — a repeatable test with a result |
| 18 | Weather / time spectacle | only when a real event happens inside it |

## Merged or dropped

- Flight / aeroplane → bucket 2 (crash) or 6 (stunt); a plane cruising is low event density.
- Realism → bucket 9.
- Cars / supercars → 2 or 4; a parked supercar has no punch.
- Military → 8; supply is too thin alone.
- Sexual / strip clubs → dropped (ad-unsafe).
- Cute things → dropped, or a rare palette cleanser.

## Mapping the 21 settings themes to buckets

| Theme (`settings.json`) | Bucket(s) |
|---|---|
| crazy | 2, 3, 4, 12 |
| npc-roasts | 1 |
| physics | 12 |
| realism | 9 |
| escapes | 8 |
| instant-karma | 3 |
| world-reactions | 1 |
| vehicle-chaos | 2 |
| hidden-details | 9 |
| animals | 1, 10 |
| flirting | 1 (ad-safe only) |
| fan-memes | not footage — never presented as gameplay |
| gun-npc | 4, 8 |
| vehicle-crash / bike-crash / plane-crash | 2 |
| swimming | 10 |
| police-chases | 8 |
| explosions | 2 |
| ragdolls | 2, 12 |
| five-things | any five distinct buckets, each with a demonstrated detail |

## Rules

1. **Pick first, label second.** While reviewing, write what actually changes on screen
   in plain words. Only then choose the bucket and theme. No pre-filter on event type.
2. **The machine gate stays.** Onset → action → consequence, settle, legibility
   (contrast ≥38, dark ≤0.72; no brightness floor, so night scenes pass), payoff peak inside the cut, native audio,
   editorial ≥21 with each of the five scores ≥4.
3. **Banned labels** remain: idle, menu, walk, park, bump, ordinary drive, smoke, drift.
   These describe padding, not a topic.
4. **One moment = one event.** The same source video can feed more than one output only
   with *different* events, never the same event twice in a batch.
