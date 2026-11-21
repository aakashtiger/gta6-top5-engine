# GTA 6 Top 5 workflow

Read `START HERE.txt`, then `top5/AI_START_HERE.txt`, and run `top5.py brief`
with `.venv/Scripts/python.exe` before doing anything else. These portable files,
not conversation memory, define the episode lifecycle and current preferences.

The launcher is `Run Top 5.cmd`. `top5.py` is the stable workspace entry point.
Production code is in `app/`; the controller is `app/top5_engine.py` and shared
renderer is `app/composition.py`. Do not create one-off builders for each topic.
`house-style.json` holds the approved voice and visual preferences.
Use exactly five distinct source clips/events, actual source audio and meaningful
theme rotation. Keep unfinished requests visible rather than exporting fewer clips.

Source policy (current user instruction): research YouTube, Instagram, X, Reddit
and Twitch for the most-viewed GTA 6 primary captures published 3–24 hours ago.
Prefer the streamer's own stream/highlight upload or original gameplay capture.
Reject third-party compilations/reposts, GTA V/5 footage, leaks, concepts,
generated footage, undated results and silent sources. Verify GTA 6 from frames,
not the upload title. Every streamer clip uses a top-half facecam / bottom-half
gameplay split; gameplay-only clips keep a properly framed full-frame view.

Each research pass supports three content types: the ranked Top 5, one standalone
45–90 second best moment from the same sources (`top5.py clips new BATCH
--request "..." --single`), and the reference creator's five-things listicle
(`top5.py new --theme five-things`). Every format opens on 2–3 seconds of the
event's own payoff with original audio and lands the narrator line inside those
3 seconds. Top 5 says "Top 5 GTA 6 TOPIC moments." and colours only TOPIC red.
The listicle needs observed real gunfire recorded in `listicle.cold_open`; never
fake the gunshot, and leave the episode blocked when that footage is absent.

Use Y: for production files, caches and render intermediates. Do not install paid
services or export browser credentials. Publication needs the user's current request
and verified account identity. Save real post URLs only after observing success.
Never bypass a failed media/research/QA check by changing its threshold or result.

Use `outputs/top5/` for active episodes, `outputs/published/` for preserved published
projects, and `data/` for history/counter observations. Do not reset history.
The fixed demos, slideshow prototype and old daily runner have been removed.
Run the relevant tests under `tests/` after changes; keep imports and paths rooted
through `app/workspace.py`. Installed runtimes remain at their existing locations.
