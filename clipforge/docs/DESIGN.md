# ClipForge design

ClipForge turns footage from YouTube, Twitch, Kick, Instagram, Facebook, X and Reddit (uploads and live streams, short and long) into finished short-form and long-form videos. It finds the moments, cuts them cleanly, adds narration and captions where the format calls for it, lets a person review and change the timeline (or skip review entirely), publishes on a schedule, and learns from how each video performs.

The editorial design comes from gta6-top5-engine, where it was researched and measured (see [craft/](craft/README.md) and section 9). ClipForge's contribution is to automate the parts that design left to an AI agent's discipline, generalise it across categories, and package it as a product. The edge-case catalog lives in [EDGE_CASES.md](EDGE_CASES.md).

## 1. Requirements

### Functional

A user picks a **category** (gaming, podcasts, sports, IRL streams, lifestyle, cars and more) and then a **format** inside it, such as "Top 5 moments", "5 things you didn't know", "Single best moment", "Stream highlights", "Viral podcast clips" or "Best bits of a car review". Each format has a target length range rather than a fixed length, because the source decides how long a good video is.

The user says how many videos to make. Sources come from links the user supplies (their own channel, a specific video, a live stream running now) and from research across platforms. Research includes every kind of source: Shorts, Reels, Twitch clips, X and Reddit videos, long-form uploads with or without a narrator, and live streams. No source type is skipped for lacking a streamer, chat or excitement.

For each video the system locates candidate events, qualifies them, assembles a timeline, writes and voices narration if the format uses it, burns in captions, and renders. The user reviews the timeline or lets it publish automatically. Review supports removing, swapping, trimming, reordering, rewriting narration or the opening line, changing the original-audio level, locking a clip, and rejecting a moment permanently. Every one of those is also available by talking to the user's own AI assistant.

Publishing targets YouTube, Instagram, Facebook, X, Reddit and TikTok, now or scheduled. A performance view shows how each video did. Learning adjusts each format from that data.

### Non-functional

Clip quality comes first; cost and speed second. Users never see prompts, recipes or learned weights. Learnings from all users reach the core system only through a guarded promotion step. Failures stay local: one bad link, one failed sheet, one model outage never sinks a batch. Every known edge case has an ID, a handler and a test.

## 2. How moments are found: locate visually, qualify on frames

This is the design from gta6-top5-engine's SOP and STORYTELLING, kept intact. The one change is who does the watching.

**The rule.** Locating is visual, cheap and complete; qualification is frame-level and only for finalists. Audio, chapters, captions, comments, chat and loudness are accelerators: none is required to cover a source, and none decides what qualifies.

**Why the original gave okayish results.** Its Stage 1 asked an AI agent to watch a 5 fps proxy of every source and write down what changed. The agent ran on DeepSeek, whose models cannot see frames, so the most important step ran blind, and an 800-line procedure was enforced by agent discipline rather than code. ClipForge keeps the design and supplies the eyes.

The stages, per source:

1. **Profile** (`profile.py`). Measure what kind of footage it is: already a short, talking, narrated b-roll, sports broadcast, raw gameplay, stream, or ambient. The profile decides which evidence to trust, never whether the source is used.
2. **Accelerators** (`signals.py`, `evidence.py`). Cheap per-second curves: audio lift over its own baseline, motion and cuts, visual novelty, scoreboard and HUD changes and event banners from on-screen text, prices and specs and demonstrations and claims in speech, topic boundaries, chapters, the "most replayed" heatmap, comment timestamps, chat velocity shifted for reaction lag. Missing channels are never a penalty.
3. **Watch** (`watch.py`). Contact sheets cover the whole source, frames stamped with source time. A vision model writes the SOP's observation log: every place where a state changes and stays changed, of any kind (physical, social, systemic, informational, a demo, a claim, a reaction, a score). Without a budget every second is watched. With one, accelerators decide the order, but a third of the budget is spread end to end so a calm demo or a silent upload is still seen.
4. **Events** (`events.py`). Each observation becomes an event with the SOP's anatomy (onset, action, response, settle, before, after, `event_key`) and is cut by SOP section 7: 1–2 s of pre-roll before the act, the response held 1.5–3 s, boundaries snapped only outward to clean sentence, pause and shot edges.
5. **Proposals without a vision model** (`moments.py`). The accelerators also propose windows by format-specific moment types, scored with continuity rules (never start right after or end right before a line carrying a moment's defining evidence; one clip, one topic) and a confidence that falls when a type's content evidence is missing. A text storyboard lets any LLM propose moments too. These keep the system useful offline and cross-check the watcher; candidates both find are marked as agreeing.
6. **Judge** (`judge.py`). A vision model fills the original repo's scorecards from frames and transcript: the moment rubric (surprise, payoff, clarity, novelty, crop readability), the 20-point story review, and the lesson and product fields. Code, not the model, applies the thresholds: 21/25 with every score at least 4; 14/20 with no zero on the turn, the visible change or the promise; every required lesson or product field present.
7. **Qualify** (`gates.py`). Finalists face the original's frame gates with its calibrated thresholds: a visible happening (the action is the local peak, covers 1.2–72% of the frame, is legible at contrast ≥ 38 and ≤ 72% black, settles to 78% of peak for 0.4 s, and leaves a real before/after change), clean boundaries (no black or mid-motion first or last frame), and numeric claims proven on screen. Two weaknesses found while porting were fixed: hard cuts are excluded from action detection, and camera pans are detected by a whole-frame shift test. Each format sets each gate to enforce, advise or off.
8. **Remember** (`ledger.py`). A rejected moment is blocked forever by canonical URL, file hash and event key, across projects, while other moments of the same video stay usable. Failures are fingerprinted, recurrence is counted, and retries are bounded.

Formats define what a moment is. A kitchen-finds recipe looks for a product named or shown, demonstrated, with the result visible; a cricket recipe for a scoring play from build-up to celebration; a podcast recipe for a complete thought with a strong opening line; a car-review recipe for a driving moment, a feature demo, a spec or price reveal, and the verdict; plain gameplay for a game event found from picture and game audio.

## 2a. Sources, narration and publishing (added after the December audit)

The full findings are in [AUDIT.md](AUDIT.md). The design consequences:

**Sources.** `platforms.py` records, per platform, the kinds of source it has, how discovery works there and whether that needs an account, and which categories it suits. Research runs every method a format's platforms offer and returns a coverage row for each, so a method that could not run is never reported as an empty result. Leads are screened on metadata once (age, length, kind, compilations) before any download. Every added source is enriched without downloading the video: platform captions, chapters and timestamped comments, with what is absent recorded. On-screen text is read only for formats that use it, within a frame budget. The same event from several channels is kept once, matched on picture and sound, preferring the original.

**Narration.** The user sets the amount (none, opening line, a line before each clip, throughout), speed, tone, language and voices; the format supplies the default and the script style. Scripts are built from what the watcher and judge recorded about each clip, fit a word budget that ends before the action, and never state a number the clip does not show or say. They are written once and rewritten only on request; the user's own lines are never replaced. Without a model, plain lines are built from recorded facts. Videos open on 2 to 3 seconds of their strongest event's payoff when the format calls for it.

**Publishing.** `connections.py` holds, per platform and per job (finding, uploading, reading results), whether access is needed, the setup steps, costs and warnings. YouTube and Instagram upload through the original repo's clients; platforms without a tested or permitted API route get an upload kit. Platforms without native scheduling are queued locally. Receipts record what was observed, including the privacy YouTube actually stored.

**Operating.** Long steps run as background jobs with progress. A system check reports what is installed, and an estimate reports how many images a run will send to a model before it starts. Renders fetch only the final clips at full quality.

## 3. Delivery: a desktop app, driven by the user's own assistant

**Decision.** ClipForge ships as a desktop app that runs the engine locally and registers itself as a local MCP server. The user's own assistant (Claude Desktop, or OpenAI's Codex, Google's Gemini CLI or any MCP client) drives it with the user's subscription.

**Why MCP, and why only MCP for subscriptions.** Anthropic's documentation states that third-party developers may not offer Claude.ai login or route requests through users' Free, Pro or Max credentials, and Anthropic has enforced this against tools that did. A downloaded app therefore cannot legitimately sign in with a user's Claude account and spend their plan in the background. What is sanctioned is the user running the provider's own app with their own subscription, which calls ClipForge's tools over MCP. That is exactly MCP's purpose.

**What runs where.**

| Work | Runs on | Paid by |
|---|---|---|
| Media work: ingest, analysis, sheets, gates, rendering | User's machine | Nobody (local) |
| Watching sheets, judging, narration, edits (interactive) | User's assistant via MCP | User's subscription |
| Unattended work: live auto-clipping, scheduled batches | User's API key (DeepSeek, OpenAI, Anthropic, Gemini, OpenRouter) or a local vision model | User |
| Accounts, licence, recipe and learning sync | Your server | You (SaaS fee) |

Unattended runs cannot use a chat subscription because nobody is in the chat; they need an API key or a local model. Subscriptions also have usage limits, and watching every sheet of a long stream is heavy, so the watch budget is a user setting.

**Protecting the code.** Anything installed on a user's machine can be reverse-engineered with effort, so compiled binaries (Nuitka) and licence checks only raise the cost. The real protection is keeping the valuable parts server-side: recipes, prompts, rubric wording and learned weights are delivered encrypted per licence and refreshed from the server, and learning aggregation happens only on the server.

**ChatGPT and DeepSeek specifics.** OpenAI documents custom MCP apps for ChatGPT Business and Enterprise/Edu on the web, published by workspace admins; individual users need a published app in OpenAI's directory, or Codex. DeepSeek's consumer app has no MCP support, so DeepSeek users bring an API key (its vision support should be checked per model before relying on it for watching).

## 4. Architecture

```
  Claude Desktop / Codex / Gemini CLI          Desktop app review studio
          (user's subscription)                       (local web UI)
                    \  MCP (local)                   /  JSON API
                     v                              v
                   +----------------------------------+
                   |  Studio service                  |  validation, persistence, gates, ledger
                   +----------------------------------+
     research  |   ingest  |   locate                    |  produce            | learn
  discover.py    ingest.py   profile -> signals/evidence   timeline, narration   learn.py --> overlays
                             -> watch -> events            captions, render      core proposals --> your server
                             -> judge -> gates             publish
```

| Module | Job |
|---|---|
| `profile.py` | Classify footage; per-profile trust in each evidence channel |
| `signals.py`, `evidence.py` | Accelerator curves for any content type |
| `watch.py` | Whole-source contact sheets, budgeted ordering, observation parsing and merging |
| `events.py` | Event anatomy, `event_key`, SOP cut boundaries |
| `moments.py` | Beats, moment-type windows, continuity and coverage rules, storyboard |
| `judge.py` | Model routing, providers, scorecards with code-side thresholds |
| `gates.py` | Happening, boundaries and claims gates |
| `ledger.py` | Rejection memory, failure ledger, bounded retries |
| `fusion.py` | Selection with overlap and creator caps, ordering |
| `timeline.py`, `narration.py`, `captions.py`, `render.py`, `publish.py`, `learn.py` | Produce, publish, learn |
| `pipeline.py`, `service.py` | One project through every stage; the API every front end calls |
| `web.py`, `static/index.html`, `mcp_server.py` | Review studio and MCP tools |

## 5. Rendering

Output sizes follow the format's aspect. Framing modes are fill, fit (sharp frame over a blurred fill) and facecam split. The gates record where the action is, so crop placement follows the action (the original's `framing.py` idea) once tracking lands. Captions follow the measured house style; in fit mode they move into the empty band. Narration ducks the original audio. The final mix is normalised to −14 LUFS; the original's measurement that winners peak near 0 dB at the impact argues for keeping transients intact rather than compressing them flat.

## 6. Model routing

| Job | Model | Effort |
|---|---|---|
| Final pass over a whole timeline; narration | claude-fable-5-2 | high |
| Vision judge on finalists; performance post-mortems | claude-opus-5-5 | high |
| Text storyboard over a whole source | claude-opus-5-5 | medium |
| Watching contact sheets | claude-sonnet-5-5 | low |
| Research planning; titles and descriptions | claude-sonnet-5-5 | medium |
| Edit intent from chat | claude-sonnet-5-5 | low |
| Transcript tagging; caption cleanup; frame captions | claude-haiku-5-5 | low |

In the MCP flow the user's assistant does the watching, judging and writing with whatever model they use; the gates hold the quality floor regardless.

## 7. Rights

Every source carries a rights basis: own, licensed, transformative or unknown. Publishing is blocked for unknown rights, for third-party footage with no commentary, and when one third-party source dominates a video. The original repo's overlay rule also applies: footage that arrives with someone else's packaging baked in is rejected.

## 8. Learning

Retention is the teacher, measured against each video's natural decay. Ridge regression, minimum samples, a 25% cap per run and absolute bounds keep noise from steering. Per-user overlays apply immediately; core changes need agreement across users and a replay benchmark. Following the original's metrics module, a metric appears only when the platform actually returned the fields it needs, and outliers are measured against each creator's own median with at least four posts.

## 9. Lineage: what came from gta6-top5-engine

| Idea | Original | ClipForge |
|---|---|---|
| Locate visually and completely; accelerators never decide | SOP 4.2, `scan.py` | `watch.py` (now with a vision model) |
| "A state that differs at the end and stays different"; pick first, label second | SOP 4.2, RESEARCH_BUCKETS | Watcher prompt, `watch.CHANGE_TYPES` |
| Event anatomy and `event_key` | SOP 6 | `events.py` |
| Cut boundaries: pre-roll, hold, stable frames | SOP 7 | `events.window`, `gates.boundaries` |
| Visible-happening gate and thresholds | STORYTELLING 3.8, `happening.py` | `gates.happening` (plus cut and pan handling) |
| Numeric claims proven on screen | `claims.py` | `gates.claims` |
| Moment rubric (21/25, each ≥ 4) | `moment_quality.py` | `judge.RUBRICS["moment"]` |
| 20-point story review, no zero on Q2/Q4/Q7 | STORYTELLING 7 | `judge.RUBRICS["story"]` |
| Lesson and product gates | `lesson.py`, `product.py` | `judge.RUBRICS["lesson"/"product"]` |
| Permanent rejection memory by URL, hash and event key | `rejections.py` | `ledger.Rejections` |
| Failure ledger, recurrence, bounded retries | `failures.py`, `critic.py` | `ledger.Failures` |
| Categories and formats as data, archetypes, applicability | `formats.py`, `formats/` | `recipes.py`, `recipes/*.json` |
| Outliers against each creator's median | `editorial/outliers.py` | `discover.Lead.outlier` |
| Measured house caption style; story-shaped narration rules | house-style.json, FIVE-THINGS-SPEC | `captions.py`, `narration.lint` |
| Distinct events, never padded, never reused | `content_pool.py` | `fusion.select`, `pipeline.build_timelines` |
| Social uploaders with OAuth refresh and privacy read-back | `app/social/` | To port into `publish.py` |
| Peak-first cold open from the same event; rank 1 first and last | STORYTELLING 3.7 | Planned in `render.py` |
| Coverage ledger: no "supply exhausted" until every method ran | `source_coverage.py`, `discovery.py` | Planned in `discover.py` |

## 10. Quality bar and roadmap

Tests prove the engine behaves; they do not prove clips are good. Before launch, build a replay benchmark of real sources across categories with human-marked events and boundaries, scored on whether the chosen clip contains the event, starts within two seconds of the marked setup, and passes the gates. Recalibrate gate thresholds there, starting with the settle rule (EC-GATE-13).

**Done.** Locate (profile, accelerators, watch, events, proposals), judge with code-side thresholds, frame gates, memory, timelines, narration with user settings and voices, captions, cold open, full-quality rendering, titles and descriptions, multi-platform research with coverage, live clipping, YouTube and Instagram publishing with a queue, upload kits, analytics fetch, review studio with connections and jobs, MCP server, rights gate, learning loop. 209 tests.

**Next.** First runs on real sources and real accounts per category, then the replay benchmark; desktop packaging with local MCP registration; verify each voice provider; uploaders for Facebook, X and Reddit; a second watch pass at 4 fps around hinted spans; action-following crops; watermark and burned-in caption detection.

**Then.** Licence and recipe sync server, learning promotion pipeline, published ChatGPT app, team workspaces.
