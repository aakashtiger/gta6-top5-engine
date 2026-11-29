# Content clipping studio workflow

Read `START HERE.txt`, then `top5/AI_START_HERE.txt`, and run `top5.py brief`
with `.venv/Scripts/python.exe` before doing anything else. These portable files,
not conversation memory, define the episode lifecycle and current preferences.

The system is category-aware. The user picks a category (video games, kitchen,
baby, sports, fitness, garden, news), then a format/subcategory. Run
`top5.py categories` or `top5.py formats --tree` to see what is active, then
`top5.py new --category CATEGORY --format FORMAT` (add `--game` on a gaming
episode). Formats live in `formats/*.json`; a shared shape lives in
`formats/archetypes.json`. A format whose status is `planned` refuses with its
real `blocked_reason`; never fake it as active. GTA 6 is one entry in
`formats/games.json`, not the definition of the system.

The launcher is `Run Top 5.cmd`. `top5.py` is the stable workspace entry point.
Production code is in `app/`; the controller is `app/top5_engine.py` and shared
renderer is `app/composition.py`. Do not create one-off builders for each topic.
`house-style.json` holds the approved voice and visual preferences.
Use exactly five distinct source clips/events, actual source audio and meaningful
theme rotation. Keep unfinished requests visible rather than exporting fewer clips.

Source policy for gaming (current user instruction): research YouTube, Instagram,
X, Reddit and Twitch for the most-viewed primary captures of the episode's game
published 3–24 hours before discovery (the review grace is 48 hours, so a lead
found inside the window stays valid while it is reviewed). A non-gaming category
uses its own format window and discovery plan; it is not judged against GTA's
freshness or game-verification rules.
Prefer the streamer's own stream/highlight upload or original gameplay capture.
Reject third-party compilations/reposts, older titles standing in for the named
game, leaks, concepts, generated footage, undated results and silent sources.
Verify the game from frames, not the upload title. Every streamer clip uses a
top-half facecam / bottom-half gameplay split; gameplay-only clips keep a
properly framed full-frame view.

Each research pass supports four content types: the ranked Top 5, one standalone
best moment from the same sources (`top5.py clips new BATCH
--request "..." --single`), the reference creator's five-things listicle
(`top5.py new --theme five-things`), and a system/money explainer
(`top5.py new --theme money-system --format gaming-explainer`). Batch-first
research is preferred: keep one shared candidate pool (`top5.py pool ...`), review
and verify each lead once, then `pool plan` allocates distinct events to the four
lanes. A plan is not a build; every existing validate/build/review gate still
applies. Never pad a lane, and never reuse an event across outputs.

Runtime is a guide, not a gate. A video may run a little longer or a little
shorter; the requirement is that it contains all the required content. Every
duration range in `settings.json`/formats (standalone ~30-60 s, ranked item
~6-18 s, listicle ~58-75 s, explainer ~55-80 s) is advisory: the engine records
the measured length (`duration_notes`, `duration-note.json`, the critic
`duration` row) instead of failing on the stopwatch. Content gates stay hard:
five distinct items, one continuous cut per ranked item, a visible happening
with a claim and a proof, wall-to-wall narration for continuous formats.
Every format opens on 2–3 seconds of the event's own payoff with original audio
and lands the narrator line inside those 3 seconds. Top 5 says "Top 5 GTA 6 TOPIC
moments." and colours only TOPIC red. Top 5 speaks only in that cold open: the
five ranked items carry their own native audio, each in one continuous cut
(with ~6–18 s as the guide, not a gate) with a beat before the onset and a full
second after the consequence. No item voice-over, no numbered lines and no word
captions over the items.
The listicle copies JayWayy's template: the spoken "In GTA 6 … five things"
promise runs over the opening action, with no gunshot beat, and the five items
then run continuously under live-style narration. Never fabricate a muzzle flash
or a stock gunshot.

Every narrated item must teach something transferable, with the setup visible.
`app/lesson.py` (block version 2) rejects an item unless it records `trigger`,
`how`, `learned`, `result`, `why_not_obvious`, `applies_to`, and a measured
`context` block: the clip opens on the situation, holds setup before the action,
and keeps the result on screen. A clip that starts mid-action teaches nothing and
is rejected even if the prose is strong. Product roundups use the same idea
through `app/product.py`: name the product, show it doing the claimed job, show
the result, state the price actually seen (or say it was not shown), and land an
honest verdict. GTA 6 lessons use the lesson gate; kitchen, baby and garden
roundups use the product gate.

The explainer is different from both. Read the source transcript first, map the
whole loop, then take one continuous chronological passage from one session and
narrate it wall to wall. No cold-open replay, no numbered steps, no stitched
creators, no gap longer than two seconds between beats. The creator's voice is
muted; our narration explains what the frames show from the first frame to the
last. An explainer is reviewed on transcript and audio as well as frames: the
build transcribes the finished export and refuses it when the spoken words do not
match the script, and `transcript-review.json` must record what is heard and what
is visible for every beat before the episode can be published.

Story is the house standard for every format, not only the listicle. Read
`top5/STORYTELLING.md` before writing narration or selecting moments: every item
or clip needs a turn and a visible consequence, the script needs one honest
discovery, the biggest change goes last, and the video ends on the consequence.
Every video opens on the crazy punch — the most extreme legible moment of the
same event, native audio, 2–3 s — then signposts the rewind. Ranked #1 must hold
the highest editorial score. Episodes are standalone anthology entries: close
this episode's promise, and use a forward hook only to tease the next one.
Narrated formats pass `storytelling.require_lint`: never "and then", and a
format that sets `script.max_sentence_words` (lesson packs use 18) also caps
sentence length. Product packs set their own cap or none, because a demo line is
not a lesson line. Gaming five-things scripts also pass the full story gate in
`app/storytelling.py`.

Use Y: for production files, caches and render intermediates. Do not install paid
services or export browser credentials. Publication needs the user's current request
and verified account identity. Save real post URLs only after observing success.
Never bypass a failed media/research/QA check by changing its threshold or result.

Use `outputs/top5/` for active episodes, `outputs/published/` for preserved published
projects, and `data/` for history/counter observations. Do not reset history.
The fixed demos, slideshow prototype and old daily runner have been removed.
Run the relevant tests under `tests/` after changes; keep imports and paths rooted
through `app/workspace.py`. Installed runtimes remain at their existing locations.
