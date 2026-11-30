# ClipForge

Finds the best moments in videos and live streams from YouTube, Twitch, Kick, Instagram, Facebook, X and Reddit, cuts them cleanly, adds narration and captions, lets you review the timeline, publishes on a schedule, and learns from how each video does.

## Run it

You need Python 3.11+ and ffmpeg on your PATH.

```
pip install -e ".[dev,voice,ocr]"
python -m pytest -q                         # 209 tests, about five minutes
python -m clipforge.web --port 8080         # review studio at http://127.0.0.1:8080
python -m clipforge.mcp_server --http       # MCP server for Claude / ChatGPT connectors
```

Optional: `pip install -e ".[transcribe]"` for local Whisper transcripts. Set `ANTHROPIC_API_KEY` to enable the server-side judge and narration.

## How it works

Every source is watched end to end by a vision model reading timestamped contact sheets, which writes down every place a state visibly changes and stays changed. Cheap accelerators (loudness, motion, on-screen text, speech cues, comments, chat) only decide what gets watched first. Each observation becomes an event with pre-roll and a held result, is judged against measured scorecards, and must pass frame gates (a visible happening, clean boundaries, numbers shown on screen). Rejected moments never come back. Formats are recipes in `clipforge/recipes/*.json`, so a new category is a data file. The editorial standard comes from gta6-top5-engine; see `docs/craft/`.

## Docs

- [docs/DESIGN.md](docs/DESIGN.md): requirements, decisions, architecture, model routing, roadmap
- [docs/AUDIT.md](docs/AUDIT.md): the end-to-end audit, what was fixed and what is still open
- [docs/EDGE_CASES.md](docs/EDGE_CASES.md): every known edge case, where it is handled and tested
- [docs/craft/](docs/craft/README.md): the measured editorial standard from gta6-top5-engine
- [CLAUDE.md](CLAUDE.md) and `.claude/agents/`: the Claude Code build team

## Credits

Format specs, house style and storytelling rules are ported from gta6-top5-engine. Archivo Black is used under the SIL Open Font License (`clipforge/assets/fonts/archivo-black-OFL.txt`).
