# Edge cases

Every ID here appears in the code where it is handled and in the test that proves it. Search the repository for an ID (for example `EC-CUT-06`) to jump from a failure to its handler and test. `tests/test_catalog.py` fails if an ID used in code or tests is missing from this file, so the catalog cannot drift.

Status **handled** means a code path and a test exist. **Open** means the case is known and planned but not yet handled; each open case names the module that will own it.

## Environment and media

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-ENV-01 | ffmpeg or ffprobe not installed | Raises `MediaError` naming the missing tool | media.py |
| EC-MEDIA-01 | File is corrupt or not a video | ffprobe failure becomes `MediaError` with the tail of stderr | media.py |
| EC-MEDIA-02 | Source has no audio track | Audio signals return zeros, the renderer adds a silent track and flags `silent_source` | signals.py, render.py, pipeline.py |
| EC-MEDIA-03 | Source duration unknown or zero | `compute_all` refuses rather than producing empty curves | signals.py |
| EC-MEDIA-04 | Phone footage with rotation metadata | Width and height are swapped so framing math sees the displayed shape | media.py |

## Sources and ingest

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-SRC-01 | Source shorter than the format's minimum clip | One whole-source candidate, flagged `source_too_short`, low score | fusion.py |
| EC-SRC-02 | Input is neither a URL nor an existing file | `IngestError` before any network call | ingest.py |
| EC-SRC-03 | Private, removed or region-blocked video, or one bad link in a batch | That link is reported in `failed`; the rest of the batch continues | ingest.py, service.py |
| EC-SRC-04 | Instagram, Facebook or X content behind login | Accepts a user-supplied cookies file for yt-dlp | ingest.py |
| EC-SRC-05 | Playlist or channel URL passed as one video | Refused with a pointer to channel expansion | ingest.py |
| EC-SRC-06 | Publish timestamp of 0 treated as missing | Uses `is not None`, not truthiness | ingest.py |
| EC-SRC-12 | The same link added twice (any URL form) | Skipped silently | service.py |
| EC-ENRICH-01 | Captions, chapters or comments can't be fetched | Each part is best-effort; the report says what was found and what was not | ingest.py |
| EC-ENRICH-02 | No captions exist and no local transcriber is installed | Transcript recorded as absent with the install hint; speech evidence drops out | ingest.py |
| EC-HQ-01 | Full-quality section download fails | Clip renders from the analysis copy and the render report says so | ingest.py, service.py |
| EC-OCR-01 | On-screen text reading costs about half a second per frame | At most 240 frames per source, then bisection between samples where a number changed | ocr.py |
| EC-OCR-02 | One frame can't be read | Skipped | ocr.py |
| EC-LIVE-03 | A moment is at the live edge and may still be unfolding | Left for the next tick (3 s guard) | live.py |
| EC-LIVE-04 | A live segment is unreadable (stream hiccup) | Skipped; the session continues | live.py |
| EC-LIVE-05 | The same live event is found again on the next tick | Suppressed by overlap and cooldown | live.py |
| EC-CHAT-01 | Live-chat replay file has partial or garbage lines | Bad lines skipped, good ones kept | ingest.py |
| EC-CHAT-02 | No chat replay exists | Empty chat list; the chat signal drops out of fusion (see EC-FUSE-02) | ingest.py |
| EC-LIVE-01 | Newest live segment is still being written | Excluded from analysis until the next segment starts | ingest.py |

## Signals and detection

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-SIG-01 | A signal is flat (no variation) | Normalises to zeros instead of amplifying noise | signals.py |
| EC-SIG-02 | Streamer or broadcast is constantly loud | Excitement is measured in dB above a rolling local baseline, so steady loudness scores near zero | signals.py |
| EC-SIG-03 | Chat reacts several seconds after the moment | Chat curve is shifted earlier by the reaction lag (default 5 s) | signals.py |
| EC-SIG-04 | Window is mostly dead air | Score multiplied by 0.6 and flagged `dead_air` | fusion.py |
| EC-FUSE-01 | Calm source with no strong peak | Still returns its single best moment rather than nothing | fusion.py |
| EC-FUSE-02 | A weighted signal is absent (no chat, no heatmap) | Dropped and the remaining weights renormalised, so absence never reads as boredom | fusion.py |

## Source profiles

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-PROF-01 | Source is already a short (reel, Short, clip, or up to 60 s, or vertical up to 3 min) | Offered whole with dead edges trimmed, if it fits the format | profile.py, moments.py |
| EC-PROF-02 | Gameplay or footage with no narrator or streamer | Profiled as `gameplay_raw` or `ambient` and found from picture, on-screen text and game audio; never skipped | profile.py |
| EC-PROF-03 | A short longer than this format's clips (a 60 s reel in a Top 5) | Also searched inside for its best part; the whole is only offered when it fits | moments.py |

## Content evidence

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-EVID-01 | Source has no OCR, comments, chapters or captions | Those channels are zero and drop out; never a penalty | evidence.py |
| EC-EVID-02 | A scoreboard or HUD number changes at the same screen position | Marks an event over the preceding 6 s, where the play happened | evidence.py |
| EC-EVID-03 | Comment timestamps past the end of the video | Ignored | evidence.py |

## Moment finding

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-MOM-01 | A moment type's evidence is absent from this source | That type produces no candidates here | moments.py |
| EC-MOM-02 | Window lacks the type's defining evidence (`require_any`) | Type score multiplied by 0.3 | moments.py |
| EC-MOM-03 | Clip would span two topics | Penalised for every moment type; talking types also rewarded for starting on a topic start | moments.py |
| EC-MOM-04 | Very long source (thousands of sentence starts) | Start points thinned evenly to bound work | moments.py |
| EC-MOM-05 | Storyboard of a long stream would overflow the model's context | Rows widened to keep at most 400 | moments.py |
| EC-MOM-06 | LLM storyboard picks are garbage, out of range or the wrong length | Snapped to clean beat boundaries or dropped | moments.py |
| EC-MOM-07 | Storyboard model fails | Logged; heuristic candidates stand | pipeline.py |
| EC-MOM-08 | Clip starts right after, or ends right before, a line carrying a moment's defining evidence ("Look at this…") | Structure penalty, so the setup and the result stay inside the clip | moments.py |
| EC-MOM-09 | Renormalising over available channels makes one weak leftover channel look confident | Confidence scaled by the share of the type's content evidence present (accelerators excluded) | moments.py |

## Watching (the eyes)

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-WATCH-01 | Budget smaller than the number of sheets | Accelerators order the sheets, but a third of the budget is spread evenly end to end so quiet footage is still seen | watch.py |
| EC-WATCH-02 | A sheet fails to render | Error names the sheet | watch.py |
| EC-WATCH-03 | Watcher reports times it never saw, one-word labels, or garbage | Dropped; unknown change types normalised | watch.py |
| EC-WATCH-04 | One event split across two sheets | Merged when the subject matches and the gap is under 2 s | watch.py |
| EC-WATCH-05 | One sheet's model call fails | Logged; other sheets continue | pipeline.py |

## Events and qualification

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-EVENT-01 | Event longer than the format allows | Cut keeps the pre-roll; flagged `response_outside_cut` if the response falls outside | events.py |
| EC-EVENT-02 | Boundary snapping could shorten pre-roll or hold | Snaps only outward: earlier start, later end | events.py |
| EC-GATE-01 | A gate set to "advise" fails | Reported on the clip without excluding it | pipeline.py |
| EC-GATE-02 | Too few frames decode | Gate fails with that reason | gates.py |
| EC-GATE-03 | Action covers almost none or almost all of the frame | Fails: a local change is required | gates.py |
| EC-GATE-04 | Action or consequence frame is flat or mostly black (death screens) | Fails legibility (contrast ≥ 38, ≤ 72% black) | gates.py |
| EC-GATE-05 | Motion never settles after the action | Fails | gates.py |
| EC-GATE-06 | No real before/after change | Fails (state difference ≥ 4.0 required) | gates.py |
| EC-GATE-07 | First or last frame is black | Boundary failure | gates.py |
| EC-GATE-08 | Clip starts or ends mid-motion | Boundary failure | gates.py |
| EC-GATE-09 | Narration states a number no frame shows | Claims gate fails | gates.py |
| EC-GATE-10 | A hard cut inside the window | Excluded from action detection; an edit is never the action | gates.py |
| EC-GATE-11 | Camera pan or tilt mistaken for action | Whole-frame shift test; fails when a shift explains over 65% of the change | gates.py |
| EC-GATE-12 | One momentarily still frame counted as settling | Calm must last 0.4 s in a row | gates.py |

## Memory

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-LEDGER-01 | Same video under different URLs (youtu.be, shorts, m., tracking) | Canonicalised before matching | ledger.py |
| EC-LEDGER-02 | Rejection without a reason | Refused; the reason is evidence for next time | ledger.py |
| EC-LEDGER-03 | A rejected event returns via a new link, a re-download or another project | Blocked by canonical URL, file hash or event key, with no expiry; other moments of the same video stay usable | ledger.py, pipeline.py, service.py |
| EC-LEDGER-04 | The same failure keeps happening | Recurrence counted; retries bounded per kind | ledger.py |

## Cut boundaries

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-CUT-01 | Start lands inside a word | Moved to the word's start | fusion.py |
| EC-CUT-02 | End lands inside a word | Moved past the word's end plus a breath | fusion.py |
| EC-CUT-03 | Window runs past the start or end of the media | Clamped, shifting the window rather than shrinking it where possible | fusion.py |
| EC-CUT-04 | Window shorter than the format minimum | Grown mostly toward the setup (65/35), because context beats tail | fusion.py |
| EC-CUT-05 | Talking formats need complete thoughts | `sentence_strict` boundary mode snaps only to sentence edges and flags otherwise | fusion.py, recipes/podcast.json |
| EC-CUT-06 | Snapping shrank the clip under the minimum | Extended to the next sentence end, or back to an earlier sentence start, never into a word | fusion.py |

## Selection and batches

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-SEL-01 | Two candidates overlap the same event | Overlap above 0.2 IoU keeps only the higher score | fusion.py |
| EC-SEL-02 | Not enough distinct moments for another video | Stops and logs; never pads a video with weak or repeated clips | pipeline.py |
| EC-SEL-03 | Several videos from one pool | No candidate is used in more than one video | pipeline.py |
| EC-SEL-04 | Same creator written differently ("Bob ", "bob", "BOB") | Creator cap compares trimmed lower-case names | fusion.py |
| EC-SEL-05 | Judge rejected everything | `build` returns an explicit warning with counts and what to do | service.py |
| EC-SEL-06 | After judging, clips the judge never saw would fill the gap | Excluded: they rank below the rejected ones | pipeline.py |
| EC-SEL-07 | The same event reposted by different channels | Kept once; needs picture and sound fingerprints to both match | pipeline.py, media.py |
| EC-SEL-08 | Same framing, different event (two episodes on one set); or blank frames | Not treated as a repost; picture alone or flat frames are not evidence | media.py, pipeline.py |
| EC-SEL-09 | Which copy of a reposted event to keep | The earlier upload, else the higher resolution | pipeline.py |

## Judge (LLM)

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-JUDGE-01 | Model wraps JSON in prose, code fences or trailing commas | Tolerant extraction; scores and trims clamped to valid ranges | judge.py |
| EC-JUDGE-02 | Provider down or output unusable | Signal score kept, candidate flagged `judge_error:<type>` | judge.py |
| EC-JUDGE-03 | Clip only makes sense with outside context | Score capped at 4 | judge.py |
| EC-JUDGE-04 | Suggested trim would cut out the payoff or leave under 3 s | Trim refused, original window kept | judge.py |
| EC-JUDGE-05 | A clip already judged comes up again | Not re-judged (no double cost) | judge.py |
| EC-JUDGE-06 | Model scores generously | The model fills the scorecard; code applies the thresholds (moment ≥ 21/25 with every score ≥ 4; story ≥ 14/20 with no zero on turn, change or promise; required lesson and product fields) | judge.py |

## Narration

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-NARR-01 | Narration longer than the clip it covers | Lint flags it; pipeline hard-fits to the word budget; renderer flags `narration_truncated` if audio still overruns | narration.py, pipeline.py, render.py |
| EC-NARR-02 | Banned phrases ("and then", calls to action), over-long sentences | Reported by `lint` | narration.py |
| EC-NARR-03 | Narration model returns invalid JSON | Logged; template or existing lines are kept | pipeline.py |
| EC-NARR-04 | Unknown narration setting | Refused | narration.py |
| EC-NARR-05 | Speed outside 0.7 to 1.5 | Refused | narration.py |
| EC-NARR-06 | A line before a clip would talk over the payoff | Its window ends 0.3 s before the action, capped at 5 s | narration.py |
| EC-NARR-07 | No model connected | Plain lines built from what the judge and watcher recorded; full narration with nothing to say is flagged `needs_script` | narration.py, pipeline.py |
| EC-NARR-08 | Line longer than its word budget | Trimmed on sentence boundaries; only a single over-long sentence is hard-trimmed | narration.py |
| EC-NARR-09 | Script states a number the clip neither shows nor says | That sentence is removed and the clip flagged `claim_removed` | narration.py, pipeline.py |
| EC-VOICE-01 | Which voice speaks a clip | Clip override, then the project's rotation, then the project voice, then the format default | voices.py |
| EC-VOICE-02 | A voice provider fails on one line | That clip is flagged `voice_failed`; the video still renders | pipeline.py |
| EC-META-01 | Title is a category ("crazy moments"), empty, too long or all caps | Lint reports it | metadata.py |
| EC-META-02 | Model writes a bad title | Replaced by the plain fallback built from the best clip | metadata.py |

## Captions

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-CAP-01 | Speech recognition emits empty tokens | Skipped | captions.py |
| EC-CAP-02 | Very fast speech makes chunks overlap or flash | Minimum display time, then overlaps trimmed | captions.py |
| EC-CAP-03 | A word is cut in half by the clip boundary | Fragments under 50 ms dropped | captions.py |

## Rendering

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-RENDER-01 | Source file missing at render time | That item fails with a clear error | render.py |
| EC-RENDER-02 | Facecam split requested but no facecam position known | Falls back to blurred fit, reported in the item report | render.py |
| EC-RENDER-03 | Paths with special characters break the subtitle filter | Captions written to a simple generated path | render.py |
| EC-RENDER-04 | One item fails in a multi-item video | Other items still render; failures listed in `failed` | render.py |

## Timeline edits

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-TL-01 | Edit refers to an item that doesn't exist | `EditError` | timeline.py |
| EC-TL-02 | Removing would go below the format's minimum items | Refused with advice to replace instead | timeline.py |
| EC-TL-03 | Replacing a locked item | Refused | timeline.py |
| EC-TL-04 | Replacement is already in the timeline | Refused, so an event never appears twice | timeline.py |
| EC-TL-05 | Timeline edited after render | Version bumped; publish refuses stale renders | timeline.py, service.py |
| EC-TL-06 | Trim leaves under 1 s | Refused | timeline.py |
| EC-TL-07 | Trim would cut out the payoff | Refused | timeline.py |

## Research

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-RES-01 | Query template needs a parameter the user didn't give | That query is skipped | discover.py |
| EC-RES-02 | Reddit result isn't a video post | Skipped | discover.py |
| EC-RES-03 | Same video found twice (tracking parameters, trailing slash) | Deduplicated on the normalised URL | discover.py |
| EC-RES-04 | Third-party compilation or reupload | Rejected by title keywords | discover.py |
| EC-RES-05 | A search adapter is down | Reported in `errors`; other adapters continue | service.py |
| EC-RES-06 | Lead older than the format's freshness window | Screened out before download, with the reason | discover.py |
| EC-RES-07 | Lead shorter than half a clip | Screened out | discover.py |
| EC-RES-08 | A method found nothing, could not run, or needs an account | Coverage row per platform and method: checked, blocked, needs setup, links only | discover.py |
| EC-RES-09 | Format needs a topic and none was given | No meaningless search; coverage says a topic is needed | discover.py |
| EC-PLAT-01 | Recipe names a platform that doesn't exist | Plan row marked unknown | platforms.py |

## Rights and publishing

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-RIGHTS-01 | Rights unknown | Publishing blocked until the user chooses own, licensed or transformative | publish.py |
| EC-RIGHTS-02 | Third-party footage with no commentary | Blocked | publish.py |
| EC-RIGHTS-03 | One third-party source makes up most of the video | Blocked | publish.py |
| EC-PUB-01 | Title or description over the platform limit | Validation error before upload | publish.py |
| EC-PUB-02 | Instagram Reel that isn't 9:16 | Validation error | publish.py |
| EC-PUB-03 | Many videos scheduled at once | Spread over daily slots with a minimum gap per platform | publish.py |
| EC-PUB-04 | YouTube stores an upload as private (API project not audited) | Privacy read back after upload; the receipt carries a warning | publishers.py |
| EC-PUB-07 | The same video published twice after a retry | One receipt and one queue entry per video and platform | service.py, publishers.py |
| EC-PUB-09 | Platform has no native scheduling (Instagram) | Queued locally and posted by the app when due | publishers.py, service.py |
| EC-PUB-10 | A queued post keeps failing | Marked failed after 3 attempts | service.py |
| EC-PERF-01 | Analytics unavailable (scope, delay, platform without metrics) | Basic counts still stored; the gap is reported per video | publishers.py, service.py |
| EC-CONN-01 | Credentials file is corrupt | Clear error; nothing overwritten | connections.py |
| EC-CONN-02 | A field the platform doesn't use | Refused | connections.py |
| EC-CONN-03 | Secrets readable by other users | File written owner-only; status never returns values | connections.py |
| EC-CONN-04 | Setup guides out of date | Flagged stale after 90 days | connections.py |
| EC-JOB-01 | Two long steps started on one project | Second refused while the first runs | service.py |
| EC-JOB-02 | A background step fails | Job marked failed with the reason; logged to the failure ledger | service.py |

## Learning

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-LEARN-01 | Too few videos to learn from | No change (needs 8 videos and 16 items) | learn.py |
| EC-LEARN-02 | Videos too young for stable metrics | Excluded under 48 hours | learn.py |
| EC-LEARN-03 | One run tries to swing a weight wildly | Ridge regression plus a 25% cap per run and absolute bounds | learn.py |
| EC-LEARN-04 | No variation in features or outcomes | No change | learn.py |
| EC-LEARN-05 | Core proposal from too few users | Not proposed (needs 3 users agreeing) | learn.py |

## Recipes and API

| ID | Situation | What the system does | Where |
|---|---|---|---|
| EC-RECIPE-01 | Recipe names an unknown archetype | Catalog refuses to load | recipes.py |
| EC-RECIPE-02 | Clip length range invalid | Catalog refuses to load | recipes.py |
| EC-RECIPE-03 | Negative signal weight | Catalog refuses to load | recipes.py |
| EC-RECIPE-04 | Moment type names an evidence channel that doesn't exist (a typo) | Catalog refuses to load | recipes.py |
| EC-API-01 | Unknown format or video count out of range | `StudioError` | service.py |
| EC-API-02 | Analyse called twice | Already-analysed sources are skipped | service.py |
| EC-UI-01 | Media URL tries to escape the project folder | 404 | web.py |
| EC-UI-02 | Bad request from the UI | Clean 400 with a readable message | web.py |

## Open cases (planned, not yet handled)

These are known from real-world clipping and must get an ID, a handler and a test before launch. Each lists the module that will own it.

| Planned ID | Situation | Planned handling | Owner |
|---|---|---|---|
| EC-SRC-07 | Twitch VOD with DMCA-muted audio segments | Detect muted spans (digital silence in a voiced stream) and exclude them | signals.py |
| EC-SRC-08 | Age-restricted or members-only video | Require cookies, else report clearly | ingest.py |
| EC-SRC-09 | Video is a letterboxed or pillarboxed vertical inside 16:9 | Crop detection before framing | media.py, render.py |
| EC-SRC-10 | Source already carries another platform's watermark (TikTok logo) | Detect and penalise; "reused content" risk | signals.py, publish.py |
| EC-SRC-11 | Source has burned-in captions that collide with ours | Detect text band, move or disable our captions | render.py |
| EC-SIG-05 | Copyrighted music bed in source audio (Content ID risk) | Music detection, mute or replace under narration | signals.py |
| EC-SIG-06 | Non-English speech | Per-language hook patterns and narration voice | signals.py, narration.py |
| EC-LIVE-02 | Live stream drops and reconnects | Recorder restarts, timeline offsets preserved | ingest.py |
| EC-LIVE-06 | Stream ends while a moment is still inside the edge guard | Final tick with the guard off | live.py |
| EC-MEDIA-05 | Variable frame rate phone footage drifts out of sync | Force constant frame rate at analysis and render | media.py |
| EC-MEDIA-06 | HDR source looks washed out | Tone-map to SDR | render.py |
| EC-RENDER-05 | Fill crop cuts off the face or the action | Face and object tracking for crop position | render.py |
| EC-PUB-05 | Platform OAuth token expired mid-batch | Refresh, retry once, then mark the post as needing reconnection | publish.py |
| EC-PUB-08 | Daylight saving shifts scheduled slots | Schedule in the user's time zone, store in UTC | publish.py |
| EC-LEARN-06 | Topic popularity, not clip choice, drove performance | Compare within topic or creator, not across | learn.py |
| EC-GATE-13 | Oscillating motion can satisfy the calibrated settle ratio | Currently caught by the before/after test; recalibrate settle on real footage | gates.py |
| EC-WATCH-06 | Events shorter than the sheet's frame step (1 s) | Second pass at 4 fps around hinted spans | watch.py |
| EC-PUB-11 | Facebook, X and Reddit uploads are manual kits | API uploaders once each is tested against a live account | publishers.py |
| EC-VOICE-03 | Edge, Kokoro, OpenAI and ElevenLabs voices have never been run against their services | Verify each | narration.py |
| EC-JOB-03 | Jobs are lost if the app restarts mid-run | Persist job state and resume | service.py |
