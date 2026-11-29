# ClipForge: rules for coding agents

Read docs/DESIGN.md before changing architecture. Read docs/EDGE_CASES.md before touching any module.
The editorial standard lives in docs/craft/ (STORYTELLING, SOP, REFERENCE-LEARNINGS). Rubrics, gates and cut rules implement it; change them only with evidence from real footage.

## Ground rules
- Quality of the finished video beats everything else. Never trade it for speed or tokens.
- Locate visually and completely (watch.py); accelerators (loudness, chat, comments, transcript cues) only order the watching and never decide what qualifies. Never pick moments from titles or text alone.
- The model fills scorecards; code applies thresholds. Never let a model's verdict bypass gates.py.
- Rejections are permanent (ledger.py). Never delete one to make something pass.
- Every new failure mode gets an EC-AREA-NN id: in the handler comment, in a test name, and in docs/EDGE_CASES.md. tests/test_catalog.py enforces this.
- Formats are data. New category or subcategory = recipe JSON, not engine code.
- Front ends (web.py, mcp_server.py) stay thin. Logic goes in service.py or below.
- Never weaken the rights gate in publish.py.
- Run `python -m pytest -q` before reporting done. All tests must pass.

## Team (subagents in .claude/agents)
| Agent | Model | Use for |
|---|---|---|
| architect | claude-fable-5-2, high | cross-module design, interface changes, phase planning |
| editorial-tuner | claude-fable-5-2, high | judge rubrics, narration prompts, reviewing real output frames |
| signal-engineer | claude-opus-5-5, high | signals.py, fusion.py, learn.py, benchmark |
| reviewer | claude-opus-5-5, high | review every diff before merge |
| media-engineer | claude-sonnet-5-5, medium | ffmpeg, render.py, media.py, ingest.py |
| integrations | claude-sonnet-5-5, medium | publishers, OAuth, discover adapters, metrics fetchers |
| frontend | claude-sonnet-5-5, medium | static/index.html, web.py |
| test-keeper | claude-sonnet-5-5, low | new tests, EDGE_CASES.md sync |
| explorer | claude-haiku-5-5, low | find code, read logs, summarise |

Flow for a feature: explorer maps it, architect plans if it crosses modules, specialist builds, test-keeper adds edge cases, reviewer approves.

## Caveman mode
Install: `claude plugin marketplace add JuliusBrussee/caveman && claude plugin install caveman@caveman`.
Use caveman style for agent-to-agent reports and status only. Never for: narration scripts, judge prompts, docs, UI copy, commit messages, anything a user reads.
