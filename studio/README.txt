GTA 6 STUDIO - local control room
=================================

WHAT IT IS
  A click-to-run window over the pipeline that already exists in this folder.
  It does not render, upload or invent anything new. It reads the same files the
  CLI writes and queues work through the same commands.

START
  Double-click Studio.cmd in the project root.
  The browser opens http://127.0.0.1:8765/ automatically.
  Stop it by closing the black window (or Ctrl+C).

  If port 8765 is busy, run:
    .venv\Scripts\python.exe -m studio --port 8766

WHAT EACH TAB SHOWS
  Overview   next slot with live countdown, worker heartbeat, video counts,
             queued slots, latest videos.
  Schedule   the slot ledger: what is scheduled, what is queued for the
             Instagram worker, what is already published, and every reviewed
             export that has no slot yet.
  Library    every video on disk, its real status, measured views and links,
             filterable by category and format.
  Analytics  only numbers a platform actually returned. One sample is a
             snapshot, not growth; formats with fewer than two sampled videos
             are not ranked. Gaps are stated, never filled. The metric
             vocabulary card defines hold at 3 s, sends/reach, non-follower
             reach, follows/reach, views/hour and outlier multiple.
  Create     choose category (Gaming is active; Kitchen finds, News & updates
             and Garden hacks stay visible as planned), then an active format
             (Top 5, listicle, standalone), topic (including vehicle/car/bike/
             plane crash, swimming, realism, NPCs, police chases, explosions,
             ragdolls, random), how many videos (1-10) and the gap between
             releases (default 120 minutes). A planned category cannot be
             queued; the API returns its blocked reason. Queuing creates a
             production job, not a fake video.

RELEASE RULES (not configurable from the UI)
  - Nothing publishes on click. A slot is queued; the worker posts Instagram
    when the slot time arrives. YouTube is uploaded private with publishAt.
  - Every video takes the next free slot after the last publication, two hours
    apart.
  - Queuing one video asks for the literal word SCHEDULE. Anything else is
    refused.
  - A job shows progress only when an episode folder actually exists on disk.

WHAT IS NOT IN THE MVP
  - No render button. Production still runs the proven CLI flow; the job queue
    records the plan and the IDs of the folders that get built.
  - No cloud login screen. Credentials stay in the existing secrets/config and
    are used by the worker and the social CLI.
  - No editing of published metadata.
  - No discovery source beyond the local Twitch pool; a job cannot invent
    footage that research has not observed.

TESTS
  .venv\Scripts\python.exe -m unittest tests.test_studio -v

FILES
  studio/paths.py      paths and JSON helpers
  studio/library.py    disk scan: videos, receipts, status
  studio/analytics.py  performance maths and no-data rules
  studio/catalog.py    formats, topics, aliases, random rotation
  studio/jobs.py       production queue and validation
  studio/api.py        FastAPI routes
  studio/static/       index.html, style.css, app.js
  data/studio-jobs.json is created on the first queued job.
