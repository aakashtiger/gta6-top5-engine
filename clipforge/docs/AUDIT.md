# End-to-end audit, 1 December 2026

This is a review of the whole system against what it is supposed to do, area by area: what the code actually did, what was wrong, what was fixed, and what is still open. "Fixed" means there is a code path and a test. Everything here was tested on synthetic footage and simulated platform services; nothing has run against real platforms yet (section 9).

## 1. How sources are found and reviewed

| Finding | Severity | Status |
|---|---|---|
| Research called YouTube search only. The Reddit and Twitch adapters existed but nothing called them, and each format's platform list was ignored | High | Fixed: `discover.run` executes every method the format's platforms offer |
| A method that found nothing was indistinguishable from one that could not run | High | Fixed: a coverage row per platform and method (checked, blocked with the error, needs an account, links only) |
| Channel and playlist links raised an error naming a function that did not exist | High | Fixed: `discover.expand_channel`; the latest videos are added and the rest listed |
| The freshness window in each format (48 hours for Top 5) was never applied; nor was any length check | Medium | Fixed: `discover.screen` rejects too old, too short, wrong kind and compilations before any download |
| Several formats had no search phrases, so hands-off runs searched for nothing | High | Fixed: default phrases per category; formats that need a topic say so |
| A link added twice was downloaded twice | Low | Fixed |
| Live links were treated like uploads and would have blocked on download | High | Fixed: live sources are recorded by the live session, never downloaded |

## 2. What the system knows about a source before choosing clips

| Finding | Severity | Status |
|---|---|---|
| Real links arrived with no transcript, chapters, comment timestamps or on-screen text. Tests passed because they injected this data; on a real URL most content evidence was empty | Critical | Fixed: `ingest.enrich` fetches platform captions, chapters and timestamped comments, falls back to local transcription when installed, and records what is absent |
| No on-screen text reader existed, so scoreboard, price and HUD evidence could never fire | High | Fixed: `ocr.py`, budgeted to 240 frames per source with bisection to place a number change within 2 s; runs only for formats that use it |
| The "numbers shown on screen" gate was written but never called | Medium | Fixed: applied to scripts; unproven numbers are removed |
| The same viral clip from several channels could fill a Top 5 | High | Fixed: picture and sound fingerprints must both match; the earlier or higher-resolution copy is kept |
| Picture-only matching would have merged different events with the same framing (two podcast episodes) | High | Fixed before shipping: sound must match too |
| After judging, clips the judge never saw could be used in place of rejected ones | Medium | Fixed in the previous round |

## 3. Categories and where their footage comes from

Each platform's fit, kinds of source and evidence are in `platforms.py`; each category's platforms, subreddits and search phrases are in its recipe pack.

| Category | Research looks at | Links accepted from | Notes |
|---|---|---|---|
| Gaming | YouTube, Twitch (top clips need a free Twitch app), Reddit; X if credits are bought | all | Kick has no search: links only |
| IRL streams | Twitch, YouTube, Reddit | all | Needs a topic or streamer name |
| Podcasts | YouTube; X if credits are bought | all | Twitch is not searched. Needs a topic |
| Sports | YouTube, Reddit; X if credits are bought | all | Instagram is links only. League footage is heavily claimed |
| Products, kitchen, home | YouTube, Reddit | all | Instagram, TikTok and Facebook have no search: links only. Needs a topic |
| Cars | YouTube, Reddit | all | Instagram is links only. Needs a topic |

Twitch is not limited to gaming by the code: any link can go into any format. Fit only decides where research looks by default.

Open: no adapter yet for X search or Kick; Instagram hashtag search through a connected business account is possible but not built.

## 4. Narration and scripts

| Finding | Severity | Status |
|---|---|---|
| One generic prompt for every category | High | Fixed: six script styles (countdown, lesson, product, explainer, commentary, sports call) chosen per format |
| The script writer was not given what the system knew about each clip | High | Fixed: each clip's watcher observation, before and after state, product or lesson fields, transcript, allowed numbers and word budget are sent |
| Narrated formats were silent when no model was connected | High | Fixed: plain lines built from recorded facts; full narration with nothing to say is flagged, not faked |
| A line before a clip could talk over the payoff | High | Fixed: it must end 0.3 s before the action, at most 5 s |
| Over-long lines were cut mid-sentence | Medium | Fixed: trimmed on sentence boundaries; audio that still overruns is sped up to at most 1.25x, then flagged |
| Scripts were rewritten on every render | Medium | Fixed: written once; rewritten only on request or when the amount changes; lines the user wrote are never replaced |
| The opening line said "Top 5" for a 3-clip video | Medium | Fixed: uses the real count |
| No peak-first cold open, though the editorial standard requires it | Medium | Fixed: 2 to 3 seconds of the same event's payoff, with the opening line over it |

## 5. Voices

| Finding | Severity | Status |
|---|---|---|
| One fixed voice per format, no choice | High | Fixed: catalogue across Edge, Kokoro (local), OpenAI, ElevenLabs and an offline test voice; one voice per video, two alternating, or a voice per clip |
| A failing voice provider failed the whole video | Medium | Fixed: that clip is flagged and the video still renders |

Open: only the offline test voice has actually run here. The Edge, Kokoro, OpenAI and ElevenLabs paths are written but unverified against their services.

## 6. User control over narration

Amount (none, one opening line, a short line before each clip, throughout), speed (0.7 to 1.5x, which scales both the speaking rate and the word budget), tone, language, and cold open on or off are per-project settings in the UI, the API and MCP. Turning narration off on footage marked "used with commentary" warns that publishing will be blocked.

## 7. Account access

| Platform | Find videos | Upload | Read results |
|---|---|---|---|
| YouTube | no account | API (OAuth desktop app, browser sign-in) | API |
| Instagram | links only | API (professional account, Meta app) | API |
| Facebook | links only | upload kit | manual |
| X | paid credits, optional | upload kit | manual |
| Reddit | no account (rate limited) | upload kit | manual |
| TikTok | links only | upload kit | manual |
| Twitch | free app for top clips | not a destination | none |
| Kick | links only | not a destination | none |

The Connections page shows this with setup steps, costs, warnings and links to each platform's own guide. Keys are stored owner-only on the user's machine and never returned. Guides carry a checked date and are flagged stale after 90 days.

Why some are upload kits: TikTok's posting rules keep unaudited apps private-only and reject apps that copy content from other platforms; X charges per post and per read; the Facebook and Reddit uploaders have not been tested against live accounts, and code that posts publicly should not ship untested.

## 8. End to end

| Finding | Severity | Status |
|---|---|---|
| Renders used the 360p analysis copy | Critical | Fixed: only the final clips are fetched at up to 1080p; fallback to the analysis copy is reported |
| No title, description or hashtags were ever written | High | Fixed: `metadata.py`, with source credits and a title lint |
| Publishing was dry-run only | High | Fixed for YouTube and Instagram (vendored from the original repo); others produce upload kits |
| No scheduling for platforms without native scheduling | Medium | Fixed: local queue posted when due |
| Performance had to be typed in | High | Fixed for YouTube (including retention) and Instagram |
| Live recorder was unused | High | Fixed: rolling buffer, clip on completion, cooldown |
| Long steps froze the UI | High | Fixed: background jobs with progress |
| No way to know what a run would cost | Medium | Fixed: estimate of images sent to the model |
| No check of what is installed | Medium | Fixed: system check with the fix for each missing piece |
| The hands-off run skipped research, watching and publishing | High | Fixed: research to upload, stopping with a reason when it cannot continue |

## 9. Still open

1. **Nothing has touched a real platform.** Downloads, captions, comments, uploads and analytics were tested against simulated services. The first real run will find things.
2. **Thresholds are calibrated on one game.** Gate and scoring numbers need real footage per category and the replay benchmark.
3. **No real voice provider has been run.** Edge, Kokoro, OpenAI and ElevenLabs are all unverified; only the offline test voice has run.
4. **Uploaders for Facebook, X and Reddit** are manual kits.
5. **Jobs do not survive a restart.**
6. **Desktop packaging and licence server** are not built; this still runs as a local Python app.
7. **Crop follows nothing.** Vertical framing is fill or blurred fit; action-following crops are not built.
8. **Watermarks and burned-in captions** from other platforms are not detected.
9. **Speech cues are English only.**
