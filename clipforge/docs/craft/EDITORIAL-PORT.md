# Editorial port: what we took from the two reference packs

This note records why the content system now varies by **category** and
**format**, what was adopted from the two MIT-licensed `Jakeschincariol` packs
reviewed for this workspace (a YouTube pack and an Instagram pack), what was
deliberately rejected, and how to add another category without touching the
renderer.

No upstream file was copied verbatim. The ideas were reimplemented against this
workspace's own disk contracts, gates and naming. The source packs' MIT licences
permit reuse with attribution; their originals and licence texts remain in their
own repositories.

## Why a registry instead of another validator

The pipeline began as a GTA 6 Top 5 builder. Expanding by cloning the Top 5
validator would bake GTA assumptions into every new kind of video:

* a game clip needs a fresh primary capture, not a product page;
* a kitchen find needs a result that is visible in the same cut as the claim;
* a news item needs a dated, on-record source, not a viral stream;
* a silent native clip has no script, no hook and no story gate, and must not
  be failed for missing them.

`app/formats.py` is the single registry. A **category** owns its source adapter
and topic list. A **format** owns discovery mode, selection rubric, script
requirements, framing, payoff definition, duration, packaging and gates.
`formats/*.json` holds the definitions; `formats/categories.json` holds the
categories.

`formats.applicability()` answers "does this rule belong to this video?" For a
format with `script.narration: false` the narration, story, pacing and hook
checks are reported as **not applicable** rather than failed. Source, media,
framing and payoff gates still apply.

## Adopted

| Idea | Where it lives | How it is used |
| --- | --- | --- |
| Beat sheet from a words-per-second estimate | `app/editorial/pacing.py` | Estimates each line, flags a late hook, an overlong beat, filler openings, abstract runs and a length miss. Advisory unless a format sets `script.pacing_enforce`. |
| Five-dimension hook score with a weakest-link discount | `app/editorial/hooks.py` | Scores specificity, address, stakes, curiosity and brevity. Always labelled non-predictive. Only formats with `script.hook_lint` run it. |
| Visible-caption window and packaging limits | `app/editorial/packaging.py` | Checks the ~125-character feed preview, hashtag count from the format, title length, disclosure and generic marketing vocabulary. Platform limits are errors; style notes are warnings. |
| Source-relative outlier ranking | `app/editorial/outliers.py` | Groups posts by creator, requires at least four posts for a median, ranks by multiple over that median, and reports the words that over-index in the top third. Thin channels are reported as skipped, never scored. |
| Metric vocabulary instead of raw views | `app/editorial/metrics.py` | Defines hold at 3 s, sends per reach, non-follower reach, follows per reach, views per hour and outlier multiple. A metric appears only when the platform returned the fields it needs. |
| Category + format contracts | `app/formats.py`, `formats/` | Each format states its discovery mode, required evidence, script shape, framing, payoff definition, duration, packaging and gates. |
| Recipe/library split from the packs | Studio Create wizard | Categories choose the adapter and topics; formats choose how the video is made. Planned categories are visible but cannot be queued. |

## Rejected, and why

* **Installing or merging the pack trees.** Their skills/tools assume their own
  folders and thresholds. We kept this workspace's controller, renderer,
  provenance and publishing receipts.
* **The formula classifier.** Its own reported accuracy was about 49%, so it
  cannot choose a topic or fail a script.
* **Hook score as a gate or a prediction.** The published validation separated
  deliberately bad hooks from real ones (AUC about 0.83) but barely separated one
  creator's hits from their misses (AUC about 0.56). It is advisory, and ranked
  formats skip it because they open on a visual payoff.
* **One universal hashtag count.** The formats set their own count (three for
  the current gaming formats, five for the planned product formats). The 125-
  character preview window is kept because it is measurable.
* **Caption automation replacing the house style.** The measured caption system
  in `app/style_reference.py` and `house-style.json` still owns the on-screen
  text. Packaging lint only checks the platform caption and title.
* **Any change to publishing.** Slots, `SCHEDULE`, YouTube `publishAt`,
  Instagram `queued`, the worker and the receipts are untouched.

## Gate ownership

Our existing gates remain the decision:

* source policy, freshness window, traction evidence, frame-level game check;
* original audio, distinct events, complete events;
* story/peak rules where a script exists;
* payoff audit, cover framing, visual review, audio review, render checks;
* the literal schedule confirmation and post receipts.

Editorial findings are written beside those gates as reports
(`editorial-review.json`, `packaging-review.json`, `format-contract.json`) and
never replace them.

## Applicability matrix (current registry)

| Format | Category | Status | Narration | Story | Pacing | Hook lint | Source adapter |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `gaming-top5` | Gaming | active | yes | yes | advisory | no | `gta6` |
| `gaming-listicle` | Gaming | active | yes | yes | advisory | no | `gta6` |
| `gaming-standalone` | Gaming | active | yes | yes | advisory | no | `gta6` |
| `kitchen-finds` | Kitchen finds | planned | yes | yes | enforced | yes | `product` (not installed) |
| `news-update` | News & updates | planned | yes | yes | enforced | yes | `news` (not installed) |
| `garden-hacks` | Garden hacks | planned | yes | yes | enforced | yes | `product` (not installed) |

A future native-only format can set `script.narration: false`; its script,
story, pacing and hook checks then appear under `not_applicable`.

## How to add a category

1. Add one row to `formats/categories.json`: `id`, `label`, `state`
   (`active` or `planned`), `summary`, `adapter`, `research`, and either
   `topics_source: "settings"` or a `topics` list ending with `random`.
2. Add one file per format under `formats/`: `id`, `aliases`, `category`,
   `label`, `engine`, `adapter`, `status`, `content_type`, `summary`,
   `discovery`, `selection`, `script`, `framing`, `payoff`,
   `duration_seconds`, `packaging`, `gates`. A `planned` format must state
   `blocked_reason`.
3. Implement the named source adapter and its verification in `app/`; add the
   category-specific payoff gate before selection can pass. Do not reuse a payoff
   definition that cannot see the result the category promises.
4. Only then change `status` to `active`. Until the adapter, evidence checks and
   payoff gate exist, the Studio refuses the job with the blocked reason.
5. Run `top5.py formats` and `tests/test_formats.py`, `tests/test_editorial.py`
   and `tests/test_studio.py`. The Studio catalog and CLI pick the new data up
   without a code change.

## What this does not change

* Exactly five distinct events for a Top 5; complete meaningful clips; peak-first
  cold open; rank 1 highest editorial score.
* Full-bleed `cover` framing and the streamer facecam/gameplay split.
* Research windows, source policy and the refusal to invent URLs, metrics,
  prices, specs, claims or receipts.
* Nothing publishes directly. Every release still takes a two-hour slot and the
  literal `SCHEDULE` confirmation.
