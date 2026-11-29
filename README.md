# gta6-top5-engine

Workflow for producing "GTA 6 Top 5" episodes: research, downloads, clip selection,
local narration, editing, review and publication, driven by an AI agent.

## Quick start

1. Double-click `Run Top 5.cmd` (Windows).
2. Click **Prepare / resume episode**, then **Copy AI handoff** and paste it into an AI agent.

For a new AI session, read `top5/AI_START_HERE.txt` and `top5/README.txt`, then run
`python top5.py brief` to resume the active episode. See `START HERE.txt` and `AGENTS.md`
for the full instructions.

## Layout

| Path | Purpose |
| --- | --- |
| `app/` | Production Python code |
| `top5/` | AI operating instructions, theme catalog, configuration |
| `studio/` | Studio UI (launched via `Studio.cmd`) |
| `formats/` | Output format definitions |
| `tools/` | Helper tools |
| `tests/` | Workflow regression checks |
| `diagnostics/` | Runtime verification records |
| `exports/` | Regenerated AI workflow ZIP |
| `maintenance/` | Cleanup and relocation records |
| `vendor/` | Vendored dependencies |

Runtime folders (`.venv/`, `models/`, `outputs/`, `data/`, etc.) are created locally and are not part of the repo.
