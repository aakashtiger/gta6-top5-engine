TOP 5 STUDIO — REUSABLE LOCAL WORKFLOW

Start with START HERE.txt in the workspace root. Production Python lives in app/;
top5.py remains the stable command entry point. Published projects are preserved
under outputs/published/, active episodes under outputs/top5/, and the AI handoff
archive under exports/. Old demonstrations and the legacy runner have been removed.

Double-click Run Top 5.cmd.
Click Prepare / resume episode, then Copy AI handoff. Paste that text into any
AI agent that can access this workspace, run Python, research the web and inspect
media. Tell it what you want, such as "make the next Top 5" or "make Top 5 NPC roasts".
The agent does the research, selection, editing, QA and requested publishing.
The same package works with another provider; no Codex thread memory, paid API
key or provider-specific prompt syntax is used.

What the click does honestly:
- Creates/resumes an episode and a complete handoff, rotating themes automatically.
- Shows the next step, export and publication status across sessions.
- Build selected episode runs local voice, Hyperframes render and final audio QA
  after the agent has supplied five inspected source moments.
- Does not pretend that the launcher itself controls an arbitrary AI chat, unlocks
  private content or has a permanent Instagram/YouTube API connection.
Browser-capable agents publish through the authenticated account's normal UI.
Changing AI clients may require that client to have local workspace/browser access.

Every episode lives at outputs/top5/<episode-id>/:
 episode.json                 portable input, sources, exact five ordered moments
 state.json                   durable stage and last error
 research.json                per-platform coverage / rejected candidates
 handoff.txt                  current state + complete AI instructions
 source-evidence/             sequential frames and timed speech per contender
 project/index.html           editable Hyperframes composition
 project/short.mp4            final export
 project/audio-review.json    final-export ASR, sound correlation and peak evidence
 project/final-frames.jpg     one final exported frame from each ranked scene
 project/visual-review.json   agent observations tied to the exact export hash
 project/youtube-description.txt / instagram-caption.txt
 publication-receipt.json     confirmed live links; per-platform resumable state

data/top5-history.json retains themes, source URLs, hashes and event keys across
sessions. It imports the already published November 18 episode so it is not reused
by accident. The published demonstration includes two user-selected Reddit clips;
one is a clearly labelled fan-made meme. Those exceptions are historical, not a
blanket waiver for future clips. Old demonstration builders are not daily runners.

Commands (from this workspace, prefix with .venv\Scripts\python.exe):
 top5.py brief
 top5.py doctor
 top5.py voice-test                 actual local narration + speech-recognition check
 top5.py new                       resume unfinished episode, otherwise create
 top5.py new --extra               explicitly start another independent episode
 top5.py new --theme npc-roasts     select a coherent theme
 top5.py research ID                bounded public discovery + native search plan
 top5.py research ID --plan-only    offline cross-platform query plan
 top5.py fetch ID --url URL --platform youtube
 top5.py fetch ID --url URL --platform youtube --refresh  refresh counters, reuse file
 top5.py fetch ID --url URL --platform reddit --file Y:\path\download.mp4
 top5.py fetch-list ID --file urls.json   batch acquisition with per-source errors
 top5.py inspect ID --source SOURCE_ID --start 10 --end 24
 top5.py validate ID
 top5.py narrate ID                 prepare local voice/native-sound tracks
 top5.py build ID                  validated selected five -> checked export
 top5.py preview ID                official background Hyperframes Studio
 top5.py review ID --file visual-review.json
 top5.py record-publish ID --platform youtube --url URL --account @AAKASHTIGER
   --verified --evidence Y:\path\publication-confirmation.jpg
 top5.py finish ID                 finish an export-only ready episode
 top5.py social doctor            ready? official API credentials in secrets/
 top5.py social youtube-login --client FILE   one-time Google consent, refresh token
 top5.py social reconcile --episode ID --apply   adopt/correct a manual upload from channel data
 top5.py social youtube-upload ID --publish-at 2026-11-21T13:00:00+05:30 --authorized
 top5.py social instagram-login --file secrets/ig-setup.json   one-time 60-day token
 top5.py social instagram-refresh  extend the stored token and Page token
 top5.py social instagram-publish ID --authorized   resumable upload of the reviewed export
 top5.py social sample ID         append raw counters from the official APIs
 top5.py social report --episode ID   measured growth, not a guess
 See top5/SOCIAL-AUTOMATION.txt for gates, limits and the credential template.

Combined five-platform research is preferred, but each platform must be actually
checked or truthfully blocked. Primary captures only: the streamer's own stream or
highlight upload, or original gameplay footage. Do not build from third-party
compilation/fails/reaction-roundup channels, reposts, GTA V/5 footage, leaks,
concepts or silent sources. Sources must be 3–24 hours old with real counters.
Streamer clips render as a top-half facecam / bottom-half gameplay split; gameplay
captures keep a properly framed full-frame view. Three outputs are supported: the
ranked Top 5, one continuous 45–90 second best clip
(top5.py clips new ID --request "..." --single), and the reference creator's
five-things listicle (top5.py new --theme five-things). Every format starts with
2–3 seconds of the event's own payoff and original audio and puts the narrator
line inside those 3 seconds. Top 5 narrates "Top 5 GTA 6 TOPIC moments." and
shows only TOPIC in red. The listicle needs observed real gunfire; it is blocked
rather than faked when that footage is absent.
Theme rotation is least-recently-used with a three-episode cooldown. The theme
catalog is top5/settings.json. No automatic erotic/pornographic theme exists.
Freshness/traction gates require recorded evidence, with user-selected exceptions
explicitly traceable. There is no minimum platform quota in the final five, but
research must check each platform or truthfully record why access was blocked.
Every build requires exactly five different source clips AND event keys. History
also detects the same canonical URL and file hash under another title/short URL.

No purchase or new cloud service is required. The existing local Kokoro voice,
Hyperframes, FFmpeg, Whisper and Python environment are reused. Large production
temp/cache files are routed to Y:\GTA6, not the system drive. Normal browser/OS
storage is separate. Existing installed model weights may be read from their
original cache; new production downloads belong in this workspace.

Durable steps survive chat changes. If a build is interrupted, rerun it for the
same episode. Published episodes are immutable; create a new episode instead.
If publication may have happened, inspect the destination before retrying.
Review, upload and publication are separate recorded states.

This is a repeatable agent-operated workflow, not a guarantee that every platform
will always supply five usable clips. A shortage remains a visible unfinished job.
No generated gameplay, false counters or silent filler is used to make it look done.
There is no automatic time-based scheduler in this package; when a user asks for a
later publish time, schedule it in the platform UI (YouTube Studio Schedule) using
the channel time zone and record that scheduled video's URL. See top5/PUBLISHING.txt.
Top5 AI Workflow.zip contains the operating instructions and source code for
another AI client. It reuses this machine's installed runtime; models, .venv,
browser logins, media and live episode history are deliberately kept on disk.
Run top5.py package after updating the workflow to refresh that archive.

INTEGRATED RESEARCH / DOWNLOAD / AUDIO CHAIN
research -> candidates.json + per-platform source health + native search URLs
fetch / fetch-list -> public yt-dlp media, metadata, content hash, source receipt
inspect -> six sequential real frames, playable excerpt, timed local Whisper ASR
validate -> 3–24h primary-capture window, measured traction, GTA 6 verification,
            five unique events, split/full layout and provenance
narrate / build -> Kokoro ONNX (af_heart), presence EQ, reduced bass, original audio
                   preserved and ducked only during brief narration
build -> Hyperframes lint/runtime/layout/contrast checks, portrait MP4, safe master
         level, final mixed-sound ASR, source correlation and audible payoff checks
review -> exported-frame observations from all five scenes tied to exact video hash
record-publish -> real per-platform permalinks and saved confirmation, no duplicates

No source audio is silently replaced with music or generated effects. MOSS is not
needed for narration; the working local Kokoro weights are already installed.
The earlier Reddit scraper is wired through app/reddit_adapter.py when approved API
credentials/imports exist. Its missing credentials are reported honestly; native
public-browser research/download remains an agent-operated fallback.

Optional end-to-end runtime diagnostic:
 .venv\Scripts\python.exe top5.py runtime-check --network
It checks real public YouTube/Instagram/X acquisition, source-frame/audio excerpt
inspection and local voice + speech recognition. Where the previously downloaded
Reddit sample is available, it tests the browser-download import path explicitly;
it does not claim anonymous Reddit API access. Diagnostic material is kept outside
the episode queue and cannot be recorded as a published episode.
