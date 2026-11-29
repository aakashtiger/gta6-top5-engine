# Craft references

These documents come from gta6-top5-engine, where they were researched and measured. They are the editorial standard ClipForge's rubrics, gates and cut rules implement. Read them before tuning judge prompts, narration, moment types or gate thresholds.

| Document | What it holds | Implemented in |
|---|---|---|
| STORYTELLING.md | The story engine, the visible-happening gate, the 20-point and episode reviews, rejection memory | `judge.py` rubrics, `gates.py`, `ledger.py` |
| SOP.md | Research funnel, event definition, cut boundaries, assembly and script rules | `watch.py`, `events.py`, `gates.boundaries` |
| REFERENCE-LEARNINGS.md | Measured teardown of what gets views; punch taxonomy; format contracts | recipes, `watch.CHANGE_TYPES` |
| RESEARCH_BUCKETS.md | "Pick first, label second"; event buckets; banned padding labels | `watch.WATCH_SYSTEM` |
| FIVE-THINGS-SPEC.md | The measured listicle reference | `recipes/gaming.json` five-things |
| EDITORIAL-PORT.md | What was adopted from the YouTube and Instagram packs and why | `discover.py` outliers, packaging |

Some passages are GTA 6 specific; the principles are general and the recipes generalise them per category.
