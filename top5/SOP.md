# Channel SOP — requirements and procedure

Read this before touching a source. It is the operating document: every step,
the criteria for passing it, and the evidence that proves it was done. Numbers
marked `[gate]` are enforced by code; `[target]` are working standards;
`[planned]` are changes still to build. Runtime ranges are `[guide]`: recorded
and reported, never a hard failure on their own — the content gates decide.

---

# 1. Product definition

## 1.1 Formats

| Format | Promise to the viewer | Length (guide) | Voice | Visual | Cadence |
|---|---|---|---|---|---|
| Standalone | "watch this one thing happen" | ~30–60 s | optional | one unbroken act | 2–3/day |
| Top 5 item | "one hit" | ~6–18 s, one cut | none | one native-audio beat | by-product |
| Top 5 | "five ranked moments" | ~35–90 s | opening only | 5 native-audio items + numerals | 1/2 days |
| Listicle | "five things you can do / didn't know" | ~58–75 s | narrator | 5 proven claims | 1/2 days |
| Explainer | "here is how this system works" | ~55–80 s | wall-to-wall narrator | one continuous session | 1/3 days |

Lengths are guides, not gates. A video may run a little long or a little short;
what must not change is the content: five distinct items on a five-things video,
one unbroken cut per ranked item, a visible happening with a claim and a proof,
and narration that covers the beat it sits on. The measured runtime is recorded
(`duration_notes`, `duration-note.json`, the critic `duration` row) so an odd
length stays visible, but it never fails an edit whose content passed.

## 1.2 What every format must feel like

- The first frame already shows the most interesting thing in the clip.
- Nothing is explained that is not also shown.
- Every cut lands on a beat, never mid-motion or mid-word.
- The video ends on the consequence, not on a card or a fade.

## 1.3 Naming

`outputs/pool/<yyyymmdd-hhmm>-<batch>/`
`outputs/clips/<yyyymmdd>-standalone-<slug>/videos/<clip>/project/short.mp4`
`outputs/top5/<yyyymmdd-hhmmss>-<id>-<theme>/project/short.mp4`
`outputs/deliverables/GTA6-<Format>-<Slug>-<yyyy-mm-dd>.mp4`

Clip ids: lowercase `[a-z0-9_-]`, ≤70 chars, describe the event
(`npc-carjack-fight`, not `clip1`).

---

# 2. Roles

| Role | Does | Never does |
|---|---|---|
| Scout (8, one per platform) | watches, timestamps, downloads, returns cards | decide format, write script |
| Curator | dedupes, scores, allocates, keeps reserve | lower a gate |
| Editor | cuts, scripts, narrates, renders | invent evidence |
| QA | runs gates, watches export, signs review | approve an unseen export |
| Publisher | schedules and uploads on request | publish without authorization |

A single person may hold several roles in one session, but the *steps* are never
skipped: a scout's card is not a selection, and a render is not a review.

---

# 3. Research

## 3.1 What counts as interesting

An event is interesting when **something changes in a way the viewer did not
predict, and the change is visible**. The change can be physical (crash, fall,
explosion), social (NPC reacts, confrontation), systemic (wanted level, money
method), or informational (a detail that changes how the game is played).

Anti-examples: driving, walking, menus, scenery, a parked car, generic traffic,
a mission cutscene, "look how pretty", anything that needs the title to be
interesting.

## 3.2 What each scout looks for (attention triggers, not filters)

- **Standalone:** a person decides to do something to the world and the world
  answers — pet the animal, confront the NPC, test the object, approach the
  stranger, steal the vehicle. One continuous take, 30–60 s, no editing needed.
- **Top 5:** short, self-contained consequences — a reversal, an escalation, an
  absurd NPC, a physics break, a stunt that lands or fails, a chase that ends in
  one beat. One continuous 6–18 s take each, with its own audio.
- **Listele:** a single visible claim — a UI interaction, a system reaction, a
  hidden animation, a price, a map quirk, a mechanic nobody uses.
- **Explainer:** a system with rules — wanted stars, insurance, money methods,
  heist setup, properties, police response. Needs several ordered proofs.

Scouts record what they see; they never reject a clip for being "off-theme".

## 3.3 Platform playbooks

| Platform | How to search | Must record | Gotchas |
|---|---|---|---|
| Twitch live | directory by game, then channel hop; chat velocity as a signal | stream id, channel, UTC start, capture time | VOD expires; grab within 24 h |
| Twitch VOD/clips | channel VOD list, clip pages | VOD id, offset, clip slug | clips are already edited — overlay check |
| YouTube live | search filter "Live", then "Recently ended" | video id, start time, live flag | live chat overlay must not be in frame |
| YouTube long-form | search + channel back-catalogue | video id, publish date, duration | compilations hide in "funny moments" titles |
| YouTube Shorts | channel shorts tab, search | video id, views, date | most carry captions/logos — reject |
| Reddit | subreddit hot/top, direct post links | post id, author, timestamp | needs OAuth or export; 403 without it |
| X | direct status links, or the public embed timeline per account; search needs login | status id, author, timestamp | video often lower bitrate |

### 3.3.1 Coverage is recorded, not asserted

The table above is the required matrix and it is enforced in code. `app/source_coverage.py`
holds one required row per method; Twitch VOD lists and Twitch clip pages are tracked
separately, because one can be full while the other is empty. `app/discovery.py` refuses
any finding that is missing its row's evidence, so a lead with no publish date, no author
or no clip slug cannot enter the pool.

```
top5.py discover youtube-long-form
top5.py discover youtube-long-form --query "gta 6 crash" --query "gta 6 npc"
top5.py discover youtube-shorts  --handle caseoh_ --handle ohnepixel
top5.py discover youtube-live    --query "gta 6"
top5.py discover twitch-live     --channel caseoh_ --channel ohnepixel
top5.py discover twitch-vods     --channel caseoh_
top5.py discover twitch-clips    --file urls.json
top5.py discover reddit          --handle GTA6
top5.py discover x               --handle RockstarGames --handle GTA6Intel
top5.py discover x               --url https://x.com/<user>/status/<id>
top5.py coverage status
top5.py coverage require
```

Findings land in `data/discovery-findings.jsonl`; coverage lands in
`data/source-coverage.json` (append-only, latest row per method wins).

Rules:

1. A method is either `checked` (with a count and what was scanned) or `blocked` (with
   the real error). There is no third state, and a blocked row cannot be written without
   its error text.
2. Zero findings is valid only when the row says what was scanned. A parse that returns
   nothing is a bug to fix, never a shortage to report.
3. `pool plan` annotates a blocked lane with the unchecked methods and holds the pool at
   `needs_coverage` until every row is recorded. `brief` always prints the coverage line.
4. Never claim "the sources are exhausted" from one page of one source. That is the exact
   failure this ledger exists to prevent.
5. Views are evidence, not a gate. A live stream has no view velocity while it airs, and a
   real capture a few hours old can legitimately have a few hundred views. Reach is
   recorded on every finding and only orders otherwise-equal leads. `gate_reach` stays
   `false` in `top5/research-settings.json`; never drop a source for a low view count.
6. Enumerate on the page, not through a search wrapper. yt-dlp's search extractor rebuilds
   the request from `search_query` alone and silently drops the `sp` filter, so
   `sp=CAI` (sort by date) and the "this week" filter had no effect — every "recent"
   run was actually all-time relevance, and the 3–24 h filter then discarded almost all
   of it. `app/discover.py` reads the public results page directly
   (`sp=CAISBAgDEAE` = sort by upload date, this week), takes the relative publish time,
   view count and duration from the tiles, walks each hit channel's uploads tab for the
   back-catalogue half of the method, then resolves only the in-window candidates to
   exact metadata in parallel.
7. Shorts are enumerated from channel shorts tabs, the `#gta6` / `#gtavi` shorts surfaces
   and shorts tiles in the date-sorted search. Every one is resolved to a real date and
   view count before it is recorded; a tile's relative text is a lead, not evidence.
8. Discovery is not acquisition. `pool status` reports `acquisition`: per method, how
   many findings exist and how many of them actually became media in the pool. A method
   with findings and `captured: 0` is an acquisition gap, not a source shortage, and it
   must be fixed before anyone says a lane is short. This is why 24 Twitch VODs and 109
   YouTube live findings sat unused while the pool held only clips: discovery proved the
   search, nothing compared it with what was fetched.
9. Never download a whole multi-hour stream. `pool fetch --section START-END` grabs only
   the window to be inspected (max 300 s); the window is recorded as the source offset and
   becomes part of the candidate key, so two windows of one stream are two events.
   `_acquire` refuses a whole-file fetch of anything longer than 30 minutes.
10. Resolution: 1080p is the ceiling for every source, including 4K uploads. A delivered
   clip is at most 60 seconds and is re-encoded anyway; 4K only adds download time.
11. Freshness is judged when the source was **found**, not when the build runs. Every
   finding carries `at` in `data/discovery-findings.jsonl`; the pool copies it to
   `discovered_at` and both `_inside_window` and `check_source_policy` compute the age
   at that moment. A lead that was 3–24 h old at discovery stays valid evidence while
   it is reviewed. The audit trail stays honest because the other end is bounded: a
   finding reviewed more than `review_grace_hours` (48 h) after discovery is expired
   and must be re-discovered, so nothing old is ever passed off as fresh.

Search strings are seeds, not gates: `GTA 6 <system> test`, `GTA 6 I tried`,
`GTA 6 can you`, `GTA 6 NPC`, `GTA 6 secret`, `GTA 6 money`, `GTA 6 24 hours`,
`GTA 6 first time`, `GTA 6 wanted level`, `GTA 6 detail`, `GTA 6 physics`.

## 3.4 Source acceptance — hard

1. GTA 6 verified from frames (HUD, characters, map, vehicles).
2. Native audio present and audible.
3. No overlay: no captions, logo, banner, watermark, emoji, UI sticker.
4. No added narration or music over the game audio. Streamer's live voice OK.
5. Resolution ≥360p, duration ≥ the cut you need.
6. Provenance recorded: `original_stream`, `creator_affiliated_highlight`,
   `original_gameplay`.
7. Creator resolved. `UNKNOWN` blocks selection.
8. Published timestamp for uploads; stream id for live.
9. Reuse basis recorded: which reference shape, what we change.

## 3.5 Source rejection — with reason codes

| Code | Reason |
|---|---|
| COMP | compilation or "funny moments" channel |
| REPOST | re-upload of someone else's capture |
| LEGACY | GTA V / older build |
| LEAK | leak, concept, fake, AI-generated |
| SILENT | no audio track or inaudible |
| OVERLAY | burned-in caption/logo/watermark |
| NARRATED | added voiceover or music over game audio |
| LOWRES | below 360p |
| CUT | source is itself an edit with jump cuts |
| UNVERIFIED | cannot prove it is GTA 6 |

## 3.6 Overlay and shorts policy

Reject any overlay, with one exception: it sits entirely outside the action area
and the 9:16 crop removes it without losing the event. The review must include
the cropped frame.

Clean Shorts may be re-edited if: no overlay, no added narration/music, game
audio present, streamer voice allowed. Re-edit must change entry point, trim,
pacing, framing and opening; same cut + new title = repost.

## 3.7 Live policy

Live streams are tier 1. `original_stream` is traction-exempt: no view floor.
Record stream id, channel, start time, capture time. Cut from the VOD, never
from a re-upload. Chat velocity is a guide, not evidence.

## 3.8 Evidence pack per candidate

`source.json`: url, platform, creator, published_at, duration, width, height,
sha256, metrics (value, observed_at), provenance, game_verification, reuse_basis.
`evidence/<id>/`: `frames.jpg` (6 stills), `inspection.json`, `speech.json`.

---

# 4. Screening funnel

## 4.1 Stage 0 — metadata (5 s per source)

Pass: right game, right length, not a compilation, not overlaid, not silent.
Fail: reject with a code. This is the only pass that ever rejects on metadata;
nothing later is decided from a title or a thumbnail.

## 4.2 Stage 1 — watch the whole source (`scan one`)

Fetch **one** review copy of the entire source at 360–480p, with its audio and a
transcript, then derive a **silent 5 fps proxy** and watch it at 12× real time.

- 5 fps is absolute, not source-relative: it is 1-in-12 of a 60 fps upload and
  does not drop to 2.5 fps on a 30 fps upload.
- A 26-minute highlight is ~2 minutes of viewing; a 6-hour VOD is ~30 minutes,
  once. That is the whole point: coverage is complete, not sampled by a hunch.
- Audio, chapters, auto-captions, comments, markers, chat rate and loudness are
  **optional accelerators**. None is required to cover a video, and none locates
  the moment. A source with no transcript and no markers is still watched end to
  end.
- The per-second visual-change strip in `delta.json` is a hint for the eye. It
  says "something moved here"; it never says what happened.

Write down the windows you saw: timestamp plus one sentence, e.g.
"3:33:20 — car upright, talking; 3:33:52 — sideways; 3:33:58 — on its roof and
stays there". The thing being spotted is a **state that differs at the end and
stays different** (busted/wasted, mission failed, wanted stars, car condition, an
NPC behaving against expectation, a mechanic the viewer did not know). It is not
a cut, a burst or a crash.

## 4.3 Stage 2 — read the window back (1 min per window)

Rewatch the window on the 5 fps proxy and state what changed, in one sentence.
Keep requires: a turn, a visible consequence, native game audio, no overlay.
A still sheet is optional evidence; it is not the review.

## 4.4 Stage 3 — finalist (the only 1080p fetch)

`pool fetch --section START-END` for the chosen 60–180 s, at up to 1080p with its
audio, then `inspect` that window for the frame-level gates: GTA 6 from the
frames, original audio, payoff window, hash. 1080p is the absolute ceiling; never
1440p or 4K, even when the upload is 4K.

## 4.5 Stop rule — one video per source type

Take **one** video per method (YouTube live, YouTube long-form, Shorts, Twitch
live, Twitch VOD, Twitch clips, X, Reddit). If that video yields nothing, take
the next one **of the same method**; the other methods keep going. Stop as soon
as each format has enough supply: 5 + 5 + 1 + 5 distinct events, never reused,
never padded. `scan queue` / `scan take` / `scan advance` record this so a
refusal is evidence and no method is silently dropped.

| Stage | Budget | If exceeded |
|---|---|---|
| 0 | 5 s/source | skip source |
| 1 | one proxy watch | mark the video reviewed and move to the next of its method |
| 2 | 1 min/window | drop |
| 3 | 5 min | drop; do not "make it work" |

---

# 5. Shortlisting criteria

## 5.1 Universal pass

- source gates (3.4) all true;
- event key unique;
- one continuous, legible act;
- native audio clean;
- crop does not cut the subject;
- a response is visible (not implied).

## 5.2 Format fit tests

**Standalone** — all must be yes:
1. Does it run 30–60 s without a cut?
2. Is there a normal intention before the act?
3. Does the world answer visibly?
4. Does it still work muted?
5. Would the first frame stop a scroll?

**Top 5** — each item:
1. Does it stand alone in 6–18 s in one continuous cut?
2. Is the consequence visible before the cut ends, with a full second of settle?
3. Is it a different kind of moment from the other four?
4. Does it work with its own native audio and no voice-over?
Set: five different events, at least three kinds.

**Listele** — each item (claim → proof → result):
1. Does the narration state one concrete claim?
2. Is that exact claim visibly proven inside the item's own window?
3. Does the item land a result or consequence?
4. Is it non-obvious to a GTA 6 player, and does it avoid repeating another item's mechanic?
5. Is there one honest discovery marker in the script?

**Explainer** — all:
1. Is it one system or money loop, not five unrelated tips?
2. Does the whole loop come from one session, in chronological order, with no gap over 2 s?
3. Does the narration explain the chain from the first frame to the last with no numbered steps?
4. Does each proof show the mechanism it explains, and does the chain end with a takeaway?
5. Did you read the transcript and listen to the finished mix, not only look at frames?

## 5.3 The 10/10 test (ship bar)

A clip is shippable only if all of these are true:

1. **Score ≥21/25** with no dimension below 4. 21 is the hard gate the code
   enforces (`min_editorial_score`). 23 remains the preferred bar when supply
   allows, but it is a preference, not a separate gate. Never ship below 21
   `[gate]`.
2. **First-frame test:** frame 1 alone is worth stopping for.
3. **Mute test:** the story survives with sound off.
4. **Rewatch test:** the second viewing still lands.
5. **One-sentence test:** you can say it in one sentence with a twist
   ("he carjacks the wrong NPC and gets dragged out").
6. **Comparison test:** better than the median of the measured reference set,
   not merely better than the last thing we made.
7. **Boundary test:** start and end are clean (section 7).
8. **Sound test:** no clipping, dialogue intelligible at phone volume.

If any fails, the clip is not shipped. It goes to reserve or is rejected — it is
never "fixed" by lowering a gate.

## 5.4 Anti-padding

Never add a fifth item that fails 5.2 just to fill the lane. A blocked lane is a
correct outcome. Reserve is where near-misses live.

## 5.5 Dedupe

Same URL, same sha256, same event_key, or perceptually identical first 3 s →
one card. Cross-platform reposts of the same capture count as one event.

A source file may supply more than one output **only when the event_key differs
and the windows do not overlap**. The ban is on repeating an event, not on using
a streamer's channel again.

## 5.6 Critic and bounded retries

A build is not accepted because the renderer exited 0. After every render and
every review, `app/critic.py` re-checks the whole edit against the manifest:
duration, narration-over-payoff, facecam crop versus observed camera, overlay or
audio tampering, duplicate event keys, review files signed against this exact
export, and the claim/proof/result shape for listele/explainer.

- A critic failure is logged in `data/failure-log.jsonl` and the build stops.
- Retries are bounded: at most **2 clip rebuilds** and **2 export rebuilds**.
  After that the source, crop or script must change. There is no endless loop.
  The budget is per input: when the manifest (source window, crop, script)
  actually changes, the counter restarts for the new attempt, while
  `data/failure-log.jsonl` keeps every earlier failure. Identical inputs still
  stop after 2.
- The same normalised failure appearing twice is marked `recurrence: 2`; it is a
  process bug, not bad luck. Fix the process before spending another render.

## 5.7 Dashboard

`app/dashboard.py` writes `studio/dashboard.json` and `studio/dashboard.html`
from the same files the pipeline uses: pools and lane plans, every format and its
gates, episode and clip states, the latest critic verdict, logged failures, and
the 120-minute release queue. The Studio window has a **Dashboard** button; the
CLI form is `.venv\Scripts\python.exe app\dashboard.py --write`. It is read-only.

---

# 6. Event definition

- **Source** = the upload/stream.
- **Event** = one thing that happens, with a beginning and a consequence.
- **Moment** = the edited clip built from one event.

Every event has: onset (normal state), action (what the player does), response
(what the world does), settle (the state after). `event_key` names the event, not
the file: `npc-carjack-fight`, `gator-turn`, `wanted-stars-red`.

`payoff_window` = the seconds inside the edited clip where the response is on
screen. It must be inside the cut `[gate]`.

---

# 7. Cut boundaries (no abrupt starts or ends)

## 7.1 Start

- Keep **1.0–2.0 s of pre-roll** before the act; for standalone, the last calm
  second before the intention.
- First frame must be stable, in focus, and legible — never a whip pan, a fade,
  a black frame, or a cut mid-motion.
- Audio starts **100–200 ms before** the first sound so no syllable is clipped;
  if starting on ambience, fade in over 80 ms.
- Never start mid-sentence or mid-word.

## 7.2 End

- Hold the response **1.5–3.0 s** after it lands.
- End on a stable frame; never during motion blur, a camera whip, or a cut.
- Audio tail 300–500 ms, fade out over 120 ms; never cut on a word or a gunshot.
- No freeze frame, no fade to black, no end card.

## 7.3 Verification

- Frame-step the first and last 12 frames at 100%.
- Listen to the first and last second at 0.5× speed.
- Watch the export on a phone with sound.
- If any boundary is dirty, move the cut, never the gate.

## 7.4 Common failures

| Symptom | Cause | Fix |
|---|---|---|
| Starts mid-action | trim begins after the act | move start back into the pre-roll |
| Starts mid-word | audio in-point after speech onset | move 150 ms earlier |
| Ends abruptly | cut before settle | extend 1–2 s |
| Ends on blur | cut on movement | move to the next stable frame |
| Click at cut | hard audio splice | 30–80 ms crossfade |

---

# 8. Assembly per format

## 8.1 Standalone

Single clip, single audio track, no transitions, no music. Native audio is the
default; an optional single line of our words, ≤6 words, may sit inside the
cold open. Nothing else on screen.

## 8.2 Top 5

Cold open = rank-1 payoff with its own audio, 2–3 s, and the only spoken line.
Then items 5→1, hard cuts only, each item one continuous native-audio take. No
per-item narration and no word captions: the item's own sound tells the beat. The
cut keeps 0.5 s before the onset and 1.0 s after the consequence, so nothing
starts or stops mid-action. The final item ends on its consequence.

## 8.3 Listicle — how items connect

- Open on rank-1 action under the promise line.
- Then 1→2→3→4→5 in script order, each starting on its own action with a spoken numeral.
- Connection devices: spoken numeral, hard cut on action, continuous music-free
  bed, matching energy; never a black frame, never a wipe, never "and then".
- Each item ends on its proof and result, not on a caption.
- No silence gap between items longer than 0.3 s.

## 8.4 Explainer - how beats connect

An explainer is not five clips. It is one passage. Read the source transcript,
map the loop, then keep one continuous chronological run inside one session: no
gap over 2 s, no repeated footage, no jump to another creator's HUD or time of
day. The narrator explains the whole chain from the first frame to the last;
there is no replayed cold open and no numbered "one, two, three". The creator's
voice is muted, so the explanation is the only voice. Visual continuity: same
save/character/location, same HUD, one camera language. No beat without visible
proof, and every spoken claim matches the frame under it. Review it on transcript
and audio, not frames alone.

## 8.5 Transitions

Allowed: hard cut, 2–3 frame dip to black only between Top 5 items if needed,
match cut. Banned: wipes, spins, zooms, whooshes, glitch transitions, stock SFX.

---

# 9. Script per format

## 9.1 Budgets

| Format | Words | Rate | Tolerance |
|---|---|---|---|
| Top 5 | opening ≤12, then 0 | 3.0 words/s | line finishes inside the 3 s open |
| Listicle | ≥150 `[gate]`, ≤110 per item | 3.5 words/s | ±8 s runtime |
| Explainer | ≥ max(100, 2.8 × runtime) `[gate]`, wall to wall | 3.5 words/s | ≤1.2 s unexplained per beat |
| Standalone | 0–12 | — | inside the 3 s hook |

## 9.2 Templates

**Top 5 opening:** "Top 5 GTA 6 <topic> moments." (exact words, topic red).
**Top 5 item:** no narration. The item's own native audio carries setup, turn and
consequence; the cut is one continuous 6–18 s take.
**Listele opening:** "In GTA 6, five things, no spoilers." or
"Five things I learned in GTA 6 this week."
**Listele item:** "<Number>. You can <claim> — <proof>, and <result>."
**Explainer beat:** one flowing line, no numeral: "<What this does>, so <what
happens next>. <The visible proof> — which means <the result>."
**Takeaway:** "So if you <action>, you get <result> — every time."

## 9.3 Language rules

- First person or direct address; present tense.
- One idea per sentence; ≤18 words per sentence.
- Concrete nouns and numbers over adjectives.
- No "and then"; use but / so / until / instead / because.
- No claims that are not visible; no invented mechanics.
- No "link in bio", no "smash follow", no engagement bait.
- Uncertainty is allowed and human: "I think", "for me", "so far".

## 9.4 Story gate (listele, explainer, Top 5 narration)

Listele each item: **claim → visible proof → result**, plus one honest discovery
marker in the whole script (`storytelling.check_claim_proof`). Explainer each step
uses the same claim/proof/result shape without requiring a personal discovery
(`storytelling.check_explainer`), and the chain itself must be one session in
order (`top5_engine.check_explainer_chain`). Top 5 has no item narration: the
only line is the 3-second opening, and the ranked items are held to the happening
and cut rules instead (`check_ranked_cut`). The critic re-runs the script checks
on the final export, so a line that no longer matches the footage fails the build.

## 9.5 Factual discipline

If the footage does not show it, it is not said. If a number is unknown, it is
not guessed. If the mechanic is unconfirmed, it is framed as observation, not
fact.

---

# 10. Narration

## 10.1 Engine and settings

Kokoro ONNX, voice `af_heart`, speed 1.04. Chain: highpass 160 Hz, −5 dB at
350 Hz, +3 dB presence at 3 kHz, loudnorm −13 LUFS, limiter TP −2.

## 10.2 Pronunciation

"GTA 6" → "G T A six"; Vice City, Leonida, Lucia, Jason spoken plainly. Numbers
spoken as words when a numeral is on screen ("five", not "5").

## 10.3 Pacing and pauses

- 3.0 words/s for the Top 5 open; 3.5 words/s for the listicle and explainer.
- Listele: 0.25–0.35 s pause between items; 0.15 s between sentences.
- Explainer: no pauses longer than 1.2 s across the passage — the voice carries
  the chain; a long silence turns it back into unexplained cuts.
- Top 5: the single opening line finishes inside 3 s `[gate]`; the items are
  silent and their own audio carries the beat.
- Stress the consequence, not the setup.

## 10.4 Mixing

Source bed −14 LUFS; intro gain 0.12; payoff 0.95; listele bed 0.55 under voice.
Top 5 items keep their native audio at payoff level with no voice over them.
Explainer mutes the creator voice entirely: the only voice is our narration, with
a low game bed for texture. Voice 3–4 dB above bed. No music. Export limiter 0.72.

## 10.5 QC

Listen end to end on phone speakers. Check: no clipped syllable, no mispronounced
name, no line longer than its visual, no narration over the payoff's native audio
where the native audio is the point. For an explainer, also read the transcript of
the finished export and confirm each beat's words match the frames under them.

---

# 11. Captions

## 11.1 Style

Archivo Black, 65 px, white, 12 px black stroke, soft shadow, y=1160, uppercase,
1–2 words per chunk, ≤11 characters, 0.14 s pop from 0.85 scale, hard cut out.

## 11.2 Chunking

- Break on meaning, not on syllable count.
- Never split a name, a number, or "GTA 6".
- One chunk per 0.25–0.5 s of speech.
- Drop filler words from captions before dropping meaning.

## 11.3 Safe areas

Bottom 320 px clear of platform UI; right 120 px clear; caption block never
covers the subject's face or the payoff.

## 11.4 Per format

- Standalone: one line, 0–2 s, ≤6 words, then nothing.
- Top 5: no word captions and no item narration; the opening line may be captioned inside its 3 s.
- Listicle: word captions; numeral on screen for the whole item.
- Explainer: no labels, arrows or numerals — the passage must read as one continuous take.

---

# 12. Framing

## 12.1 Decision tree

1. Gameplay only → full frame, `cover`, subject centred, HUD preserved.
2. Facecam visible → split: cam top y=300 h=660, gameplay y=960 h=960.
3. Facecam adds nothing (no reaction) → full-frame gameplay, not a tiny cam.
4. Multi-subject action → widen the crop, never crop a participant out.

## 12.2 Measuring a face crop

Detect the face box in three frames across the clip, union the boxes, add 10%
margin, convert to the top-half region. Store the measured box; never guess.

## 12.3 Crop focus

Compute the action box; set focus 0–100 so the box stays inside the 9:16 crop.
The payoff audit re-checks containment `[gate]`.

## 12.4 Per format

| Format | Framing |
|---|---|
| Standalone | full frame; split only if the cam is part of the reaction |
| Punchline | full frame |
| Top 5 | split for streamers, full for gameplay-only |
| Listicle | split for streamers, full otherwise; numeral top-left |
| Explainer | split for streamers, full otherwise; no labels, no inset — the passage must look continuous |

---

# 13. Quality gates

| Gate | Measure | Pass |
|---|---|---|
| Legibility | contrast, dark fraction | ≥38, ≤0.72 (no brightness floor; night scenes are valid) |
| Audio | quiet fraction, median RMS, peak, mono fold | ≤0.15, >−30 dB, <0.9999, ≥−12 dB |
| Happening | action length, tail, state change | 0.2–5 s, ≥0.35 s, ≥4 |
| Payoff | peak position inside cut | tolerance 0.75 s, ≥45% of window |
| Editorial | 5 scores | each ≥4, total ≥21 |
| Story | turn, consequence, voice | all true |
| Narration | words, rate | within budget |
| Top 5 cut | one take, lead, settle | ~6–18 s (guide), 0.5 s lead, 1.0 s tail |
| Explainer chain | one source, order, gaps | one source, no repeat, ≤2 s gap |
| Explainer transcript | ASR of the export vs script | coverage ≥0.8, creator voice absent |
| Framing | measured crop | subject inside |
| Claim/proof/result | claim, visible proof, result | all three per item |
| Critic | whole-edit re-check | no failed check |
| Review | export sha, observation | exact match |

A failed gate is fixed by changing the clip, never the threshold. Every failure is
appended to `data/failure-log.jsonl`; a recurrence means the same weak input is
being retried.

---

# 14. Build and render

Project: `project/timeline.json`, `assets/`, `captions.ass`, `short.mp4`,
`preview.mp4`, `audio-report.json`, `review.json`.

Preview 540p → watch → final 1080×1920, H.264 CRF 18–20, AAC 192k, faststart.
Manifest hash before and after render; a changed input invalidates the render.

---

# 15. Review

Review file fields: `export_sha256`, `passed`, `observation`, `payoff_observation`.

Checklist:
1. Watched the exact export, with sound.
2. First frame and last frame clean.
3. No cut mid-word or mid-action.
4. Captions legible at phone size, inside safe areas.
5. Claim visible where spoken.
6. Audio no clipping, dialogue intelligible.
7. Nothing on screen that is not allowed.
8. Not a repost; the edit is ours.

Explainer review is not frames alone. Also read the finished transcript, listen to
the full mix, and write `transcript-review.json` with `export_sha256`, `passed`,
`listened: true`, `creator_voice_audible: false`, and five `steps` entries giving
what is `heard` and what is `visible` for each rank. The build refuses the review
when the ASR of the export does not match the script.

Reject → rebuild; never edit the review to pass. `critic.review_episode` /
`critic.review_clip` must also pass on the exact export sha; its report is saved
as `project/critic-report.json`. The review is refused if the critic finds a
stale crop, narration over the payoff, a duplicate event or a review signed for
a different file.

---

# 16. Packaging

- Title ≤40 chars for the Top 5 second line; the platform title may be longer.
- Description: hook line, credits per source (platform + creator + URL), disclosure
  "Synthetic narration. Fan edit; not affiliated with Rockstar Games."
- Hashtags: 3 for gaming formats.
- Cover frame: the payoff frame, no text.
- No clickbait that the video does not pay off.

---

# 17. Publishing and scheduling

- One video every **two hours**; `release_gap_minutes: 120`,
  `schedule_only: true` `[gate]`.
- Explicit current request required; account must be `@AAKASHTIGER` (YouTube) or
  `aakashtiger10` (Instagram).
- Upload → platform returns id → write receipt with real permalink.
- A scheduled YouTube upload is `status: scheduled` in the receipt, not
  `published`: it is private with `status.publishAt` until the platform flips it.
  The episode stays `finished`; only a later confirmation changes the receipt to
  `published`. Treating the upload response as publication makes the dashboard,
  the cadence anchor and the duplicate guard lie about the release.
- Instagram has no native schedule; its slot waits in the ledger for
  `social run-due`, which marks it published only from the Graph API response.
- Instagram ingests by public URL.
- No credentials → report blocked; never fake a publish.

---

# 18. Analytics

Samples at +24 h, +72 h, +7 d in `data/social-performance.json`. A metric the
platform did not return stays absent, never zero. Retro per video: hold at 3 s,
drop-off point, hook vs payoff, bucket performance. Retros change weights, never
thresholds.

---

# 19. Adding a category (kitchen finds, etc.)

A category is a folder of contracts, not a fork of the pipeline.

1. Add `formats/<category>.json` with: id, label, engine, adapter, content type,
   discovery mode, selection rubric, script rules, framing, payoff definition,
   duration, packaging, gates.
2. Add the topic list to `formats/categories.json`.
3. Universal gates stay: source provenance, no overlay, audio, legibility,
   distinct events, review, publish authorization.
4. Category gates change: what counts as verification (game frames vs product
   page), what counts as a payoff (visible result), narration needs.
5. A format with `script.narration: false` marks script/story gates as not
   applicable instead of failing them.

Worked example — kitchen finds: source is the product page or the creator's own
demo, payoff is the result visible in the same cut as the claim, no game
verification, same legibility/audio/review gates, ~30–60 s (guide), native or
narrated depending on the format.

---

# 20. Appendices

## A. Banned labels

idle, menu, walk, park, bump, ordinary drive, smoke, drift.

## B. Banned phrases

"and then", "link in bio", "smash that follow", "you won't believe",
"wait for it" (unless the payoff is inside 2 s), "part 2" without a part 2.

## C. Decision tree

Source → overlaid? reject. Silent? reject. Edited/compilation? reject.
GTA 6? verify. Then: continuous 30–60 s with response → standalone.
Self-contained 8–22 s with consequence → Top 5 pool. One-shot provable claim →
listele. 5 ordered proofs of one system → explainer.

## D. One-page ship checklist

- [ ] source gates pass, hash matches
- [ ] event key unique
- [ ] boundaries clean (first/last 12 frames)
- [ ] claim visible where spoken
- [ ] score ≥23, none <4
- [ ] audio clean, voice mix correct
- [ ] captions in safe area, no split names
- [ ] framing measured, subject inside
- [ ] no overlays, no banned elements
- [ ] critic report passed on the exact export (no stale crop, overlap, overlay or duplicate event)
- [ ] failure log has no unexplained recurrence
- [ ] review file signed on the exact export
- [ ] schedule slot ≥2 h after previous
- [ ] authorization recorded
