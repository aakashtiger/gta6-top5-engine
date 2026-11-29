"""MCP server: drive ClipForge from Claude, ChatGPT or any MCP client.

Run remotely (hosted; code never leaves your server):
    python -m clipforge.mcp_server --http --port 8000
Users add https://your-host/mcp as a custom connector in Claude / ChatGPT.

The user's own subscription does the conversational reasoning: picking a format,
choosing sources, judging shortlisted clips from the contact-sheet images we
return, rewriting narration, asking for edits. The heavy media work and the
quality gates run here.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from mcp.server.mcpserver import Image, MCPServer

from .service import Studio

INSTRUCTIONS = """ClipForge makes short/long videos from clips across YouTube, Twitch, Kick,
Instagram, Facebook, X and Reddit. Typical flow:
1 list_formats -> ask the user which category/subcategory and how many videos.
2 create_project -> add_sources (user links) and/or research (find leads, confirm with user).
3 analyse -> get_watch_sheets: look at every sheet and report what visibly changed with
  submit_observations (this is the most important step: you are the eyes) -> get_shortlist ->
  look at each contact sheet and fill the scorecard -> submit_judgements.
4 build -> show the timeline; apply edit_timeline ops the user asks for (alternatives for replacements).
5 render -> publish (rights gate may block; explain why).
Be a harsh judge: reject clips without a visible setup and payoff."""

mcp = MCPServer("clipforge", instructions=INSTRUCTIONS)
studio = Studio()


def _j(x) -> str:
    return json.dumps(x, ensure_ascii=False, indent=1)


@mcp.tool()
def list_formats() -> str:
    """List categories and their subcategories (formats) with archetype, item counts and target length."""
    return _j(studio.formats())


@mcp.tool()
def create_project(format_id: str, videos: int = 1, params: dict | None = None, auto_publish: bool = False) -> str:
    """Start a project. format_id like 'gaming/top5-moments'. params e.g. {"game": "GTA 6", "topic": "police"}."""
    return _j(studio.create_project(format_id, videos, params, auto_publish))


@mcp.tool()
def add_sources(project_id: str, urls: list[str], rights: str = "unknown") -> str:
    """Add videos/streams/channels-videos by URL. rights: own | licensed | transformative | unknown.
    Unknown rights block publishing until the user confirms."""
    return _j(studio.add_sources(project_id, urls, rights))


@mcp.tool()
def research(project_id: str, max_leads: int = 20) -> str:
    """Search platforms for candidate source videos for this format. Show leads to the user (or pick
    the best yourself if they asked for full automation), then call add_sources."""
    return _j(studio.research(project_id, max_leads))


@mcp.tool()
def analyse(project_id: str) -> str:
    """Detect moments in every downloaded source (audio, motion, chat, heatmap, speech signals)."""
    return _j(studio.analyse(project_id))


@mcp.tool()
def get_watch_sheets(project_id: str, budget_per_source: int = 12, offset: int = 0, limit: int = 6) -> list:
    """Contact sheets covering the sources (frames stamped with source time). For each sheet, call
    submit_observations with every moment where a state changes and stays changed. Page with offset."""
    pkts = studio.watch_packets(project_id, budget_per_source)
    out: list = [f"{len(pkts)} sheets in total; showing {offset}..{min(len(pkts), offset + limit) - 1}.\n"
                 + (pkts[0]["system"] if pkts else "")]
    for pk in pkts[offset:offset + limit]:
        out.append(f"SHEET source_id={pk['source_id']} sheet={pk['sheet']} start={pk['start']} end={pk['end']} "
                   f"step={pk['step']}\n{pk['prompt']}")
        out.append(Image(path=pk["image"]))
    return out


@mcp.tool()
def submit_observations(project_id: str, source_id: str, sheet: int, start: float, end: float,
                        observations: list, step: float = 1.0) -> str:
    """observations = [{start, end, subject, before, after, what_changed, change, confidence}] in source seconds."""
    return _j(studio.submit_observations(project_id, source_id,
                                         {"sheet": sheet, "start": start, "end": end, "step": step}, observations))


@mcp.tool()
def reject_clip(project_id: str, video_index: int, item_id: str, reason: str) -> str:
    """Reject a clip permanently (it never returns, even via another link). Replaces it if possible."""
    return _j(studio.reject(project_id, video_index, item_id, reason))


@mcp.tool()
def get_shortlist(project_id: str, limit: int = 8) -> list:
    """Shortlisted clips to judge. Returns the judging prompt plus a contact-sheet image per clip
    (frames left-to-right, top-to-bottom). Reply with submit_judgements."""
    out: list = []
    for pkt in studio.judge_packets(project_id)[:limit]:
        out.append(f"CANDIDATE {pkt['candidate_id']}\n{pkt['prompt']}")
        if pkt.get("contact_sheet"):
            out.append(Image(path=pkt["contact_sheet"]))
    return out or ["No candidates. Run analyse first."]


@mcp.tool()
def submit_judgements(project_id: str, verdicts: dict) -> str:
    """verdicts = {candidate_id: {score, verdict, setup_visible, payoff_visible, needs_outside_context,
    trim:{start_delta,end_delta}, hook_line, label, reason}}"""
    return _j(studio.submit_judgements(project_id, verdicts))


@mcp.tool()
def build(project_id: str) -> str:
    """Assemble timelines (one per requested video) from the best distinct moments."""
    return _j(studio.build(project_id))


@mcp.tool()
def get_timeline(project_id: str, video_index: int = 0) -> str:
    """Show one video's timeline: items, timings, narration, transcript excerpts."""
    return _j(studio.timeline_view(project_id, video_index))


@mcp.tool()
def alternatives(project_id: str, video_index: int = 0, n: int = 5) -> str:
    """Unused moments that can replace a clip the user dislikes."""
    return _j(studio.alternatives(project_id, video_index, n))


@mcp.tool()
def edit_timeline(project_id: str, video_index: int, op: str, args: dict) -> str:
    """Edit a timeline. op/args:
    remove {item_id} | move {item_id,to_index} | replace {item_id,candidate_id} |
    trim {item_id,start_delta,end_delta} | narration {item_id,text} | hook {text} |
    audio {item_id,native_gain} | lock {item_id,locked}"""
    return _j(studio.edit(project_id, video_index, op, args))


@mcp.tool()
def render(project_id: str) -> str:
    """Generate narration and render every timeline to a finished video."""
    return _j(studio.render(project_id))


@mcp.tool()
def publish(project_id: str, platforms: list[str], schedule: bool = True, metadata: dict | None = None) -> str:
    """Publish or schedule rendered videos. platforms: youtube, instagram, facebook, x, reddit, tiktok.
    metadata = {"0": {"title": ..., "description": ...}} per video index."""
    return _j(studio.publish(project_id, platforms, schedule, metadata))


@mcp.tool()
def automate(project_id: str, platforms: list[str] | None = None) -> str:
    """No-review mode: analyse, judge (server model), build, render, and publish if auto_publish."""
    return _j(studio.automate(project_id, platforms))


@mcp.tool()
def performance(format_id: str | None = None) -> str:
    """Published video metrics joined to the choices that made them."""
    return _j(studio.performance(format_id))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--http", action="store_true")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--data", default=None)
    a = ap.parse_args()
    if a.data:
        studio.data_dir = Path(a.data)
    if a.http:
        mcp.run("streamable-http", port=a.port)
    else:
        mcp.run("stdio")


if __name__ == "__main__":
    main()
