"""Studio service (what every front end calls) and the MCP surface."""
import asyncio
import json

import pytest

from clipforge.render import RenderOpts
from clipforge.service import Studio, StudioError
from conftest import FakeLLM, make_moment_video, speech_words


@pytest.fixture(scope="module")
def clips(media_dir):
    return [str(make_moment_video(media_dir / f"svc{i}.mp4", ev_start=ev)) for i, ev in enumerate((12, 25, 40))]


@pytest.fixture
def studio(tmp_path):
    return Studio(data_dir=tmp_path, tts_cfg={"provider": "tone"})


def small(st, pid):
    r = st.project(pid).recipe
    return RenderOpts(aspect=r["aspect"], scale=0.25, framing=r.get("framing", "auto"), preset="ultrafast")


def test_review_flow_with_external_judge_EC_SRC_03(studio, clips):
    pid = studio.create_project("gaming/top5-moments", params={"game": "GTA 6"})["project_id"]
    res = studio.add_sources(pid, clips + ["https://nope.invalid/x", "not-a-url"], rights="own")
    assert len(res["added"]) == 3 and len(res["failed"]) == 2          # bad links don't sink the batch
    studio.analyse(pid)
    again = studio.analyse(pid)                                          # EC-API-02 idempotent
    assert again["candidates_per_source"] == {}
    pkts = studio.judge_packets(pid)
    assert pkts and all(p["contact_sheet"] for p in pkts)
    verdicts = {p["candidate_id"]: {"score": 8, "verdict": "keep", "label": "big jump"} for p in pkts}
    verdicts["cand_unknown"] = {"score": 1}
    sub = studio.submit_judgements(pid, verdicts)
    assert len(sub["rejected"]) == 1
    tl = studio.build(pid)["videos"][0]
    assert len(tl["items"]) == 3

    # user edits: narration, replace with alternative, trim
    first = tl["items"][0]["item_id"]
    studio.edit(pid, 0, "hook", {"text": "Top 3 GTA 6 chaos moments."})
    alts = studio.alternatives(pid, 0)
    if alts:
        studio.edit(pid, 0, "replace", {"item_id": first, "candidate_id": alts[0]["candidate_id"]})
    view = studio.timeline_view(pid, 0)
    studio.edit(pid, 0, "trim", {"item_id": view["items"][1]["item_id"], "start_delta": -0.5})
    with pytest.raises(StudioError):
        studio.edit(pid, 0, "explode", {})

    studio.render(pid, small(studio, pid))
    out = studio.publish(pid, ["youtube", "instagram"])
    assert not out["blocked"] and len(out["results"]) == 2

    # stale render guard EC-TL-05
    studio.edit(pid, 0, "hook", {"text": "changed"})
    with pytest.raises(StudioError):
        studio.publish(pid, ["youtube"])


def test_unknown_rights_block_publish_EC_RIGHTS_01(studio, clips):
    pid = studio.create_project("gaming/best-moment")["project_id"]
    studio.add_sources(pid, clips[:1])
    studio.analyse(pid)
    studio.build(pid)
    studio.render(pid, small(studio, pid))
    out = studio.publish(pid, ["youtube"])
    assert out["blocked"] and "rights unknown" in out["blocked"][0][0]


def test_automate_with_server_judge(tmp_path, clips):
    st = Studio(data_dir=tmp_path, llm=FakeLLM(), tts_cfg={"provider": "tone"})
    pid = st.create_project("gaming/best-moment", auto_publish=True)["project_id"]
    st.add_sources(pid, clips[1:2], rights="own")
    for src in st.project(pid).sources.values():
        src.words = speech_words(ev=25)                 # clips[1] has its event at 25 s
    st.analyse(pid)
    st.judge_server(pid)
    st.build(pid)
    rep = st.render(pid, small(st, pid))
    assert rep and not rep[0]["failed"]


def test_everything_rejected_gives_actionable_warning_EC_SEL_05_06(tmp_path, clips):
    st = Studio(data_dir=tmp_path, llm=FakeLLM())
    pid = st.create_project("gaming/best-moment")["project_id"]
    st.add_sources(pid, clips[:1], rights="own")        # no transcript -> FakeLLM rejects all
    st.analyse(pid)
    st.judge_server(pid)
    out = st.build(pid)
    assert out["videos"] == [] and "rejected" in out["warning"]


def test_project_reload_from_disk(tmp_path, clips):
    st = Studio(data_dir=tmp_path)
    pid = st.create_project("gaming/best-moment")["project_id"]
    st.add_sources(pid, clips[:1], rights="own")
    st.analyse(pid)
    fresh = Studio(data_dir=tmp_path)                                   # new process, same disk
    assert fresh.project(pid).candidates


def test_api_input_validation_EC_API_01(studio):
    with pytest.raises(StudioError):
        studio.create_project("gaming/nope")
    with pytest.raises(StudioError):
        studio.create_project("gaming/best-moment", videos=0)
    with pytest.raises(StudioError):
        studio.project("proj_missing")


def test_learning_end_to_end(studio):
    from test_editorial import _rec
    from clipforge.models import to_dict
    studio.record_performance([to_dict(_rec(i, i % 4 != 0)) for i in range(24)])
    before = studio.catalog["gaming/top5-moments"]["signals"]["audio_excitement"]
    res = studio.learn("gaming/top5-moments")
    assert "signals" in res["changes"]
    assert studio.catalog["gaming/top5-moments"]["signals"]["audio_excitement"] > before
    assert studio.learn("podcast/hot-takes")["changes"] == "not enough data yet"


def test_mcp_tools_listed_and_callable(tmp_path, clips, monkeypatch):
    from clipforge import mcp_server
    monkeypatch.setattr(mcp_server, "studio", Studio(data_dir=tmp_path))

    async def go():
        tools = {t.name for t in await mcp_server.mcp.list_tools()}
        assert {"list_formats", "create_project", "add_sources", "get_shortlist", "submit_judgements",
                "build", "edit_timeline", "render", "publish", "automate", "performance"} <= tools
        r = await mcp_server.mcp.call_tool("create_project", {"format_id": "gaming/best-moment"})
        pid = json.loads(r.content[0].text)["project_id"]
        await mcp_server.mcp.call_tool("add_sources", {"project_id": pid, "urls": clips[:1], "rights": "own"})
        await mcp_server.mcp.call_tool("analyse", {"project_id": pid})
        r = await mcp_server.mcp.call_tool("get_shortlist", {"project_id": pid, "limit": 2})
        kinds = [c.type for c in r.content]
        assert "image" in kinds and "text" in kinds                     # user's model sees real frames
    asyncio.run(go())
