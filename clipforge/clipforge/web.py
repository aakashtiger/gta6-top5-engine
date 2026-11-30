"""Review studio web app. JSON API over Studio + one static page.

    python -m clipforge.web --port 8080

Long operations run in a threadpool so the server stays responsive. A proper
job queue with progress events replaces this in phase 2 (docs/DESIGN.md).
"""
from __future__ import annotations

import argparse
from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from .connections import ConnectionError_
from .service import Studio, StudioError
from .timeline import EditError

STATIC = Path(__file__).parent / "static"


def build_app(studio: Studio) -> Starlette:
    async def body(req: Request) -> dict:
        try:
            return await req.json()
        except Exception:
            return {}

    def guard(fn):
        async def wrapped(req: Request):
            try:
                return JSONResponse(await fn(req))
            except (StudioError, EditError, ConnectionError_, KeyError, ValueError) as e:     # EC-UI-02 clean 400s
                return JSONResponse({"error": str(e).strip("'\"")}, status_code=400)
        return wrapped

    pid = lambda r: r.path_params["pid"]                                       # noqa: E731
    idx = lambda r: int(r.path_params["i"])                                    # noqa: E731

    async def index(_):
        return FileResponse(STATIC / "index.html")

    async def formats(_):
        return studio.formats()

    async def projects(req):
        if req.method == "POST":
            b = await body(req)
            return studio.create_project(b["format_id"], int(b.get("videos", 1)), b.get("params") or {},
                                         bool(b.get("auto_publish")))
        return studio.list_projects()

    async def project(req):
        return studio.summary(pid(req))

    async def sources(req):
        b = await body(req)
        urls = [u.strip() for u in b.get("urls", []) if u.strip()]
        if not urls:
            raise StudioError("paste at least one link")
        return await run_in_threadpool(studio.add_sources, pid(req), urls, b.get("rights", "unknown"))

    def step(name):
        async def run(req):
            b = await body(req)
            fn = {"analyse": studio.analyse, "judge": studio.judge_server, "build": studio.build,
                  "render": studio.render}[name]
            res = await run_in_threadpool(fn, pid(req))
            return res if name != "render" else {"renders": res}
        return run

    async def publish(req):
        b = await body(req)
        return await run_in_threadpool(studio.publish, pid(req), b.get("platforms", []), bool(b.get("schedule", True)))

    async def tl(req):
        return studio.timeline_view(pid(req), idx(req))

    async def alts(req):
        return studio.alternatives(pid(req), idx(req), 8)

    async def edit(req):
        b = await body(req)
        return studio.edit(pid(req), idx(req), b["op"], b.get("args") or {})

    async def reject(req):
        b = await body(req)
        return studio.reject(pid(req), idx(req), b["item_id"], b.get("reason", ""))

    async def thumb(req):
        p = await run_in_threadpool(studio.thumb, pid(req), req.path_params["cid"])
        return FileResponse(p) if p else Response(status_code=404)

    async def media(req):
        p = studio.project(pid(req))
        root = p.dir.resolve()
        f = (root / req.path_params["path"]).resolve()
        if root not in f.parents or not f.is_file():                           # EC-UI-01 traversal
            return Response(status_code=404)
        return FileResponse(f)

    # ---- sources, research, narration, metadata
    async def plats(_):
        return studio.source_matrix()

    async def research(req):
        b = await body(req)
        return await run_in_threadpool(studio.research, pid(req), int(b.get("max_leads", 20)))

    async def narr(req):
        b = await body(req) if req.method == "POST" else None
        return studio.narration_settings(pid(req), b or None)

    async def voice_list(req):
        return studio.voices(req.query_params.get("language"))

    async def script(req):
        b = await body(req)
        return await run_in_threadpool(studio.preview_script, pid(req), bool(b.get("regenerate")))

    async def meta(req):
        b = await body(req)
        return studio.set_metadata(pid(req), idx(req), b.get("title"), b.get("description"), b.get("hashtags"))

    async def estimate(req):
        q = req.query_params.get("budget")
        return await run_in_threadpool(studio.estimate, pid(req), int(q) if q else None)

    # ---- connections and checks
    async def conns(_):
        return studio.connection_status()

    async def conn_set(req):
        return studio.connect(req.path_params["name"], await body(req))

    async def conn_test(req):
        return await run_in_threadpool(studio.test_connection, req.path_params["name"])

    async def yt_signin(_):
        from . import publishers
        return await run_in_threadpool(publishers.connect_youtube, studio.connections)

    async def doctor(_):
        return studio.doctor()

    async def due(_):
        return await run_in_threadpool(studio.publish_due)

    # ---- long steps as background jobs
    async def job_start(req):
        b = await body(req)
        kind = req.path_params["kind"]
        fns = {"analyse": lambda: studio.analyse(pid(req)), "build": lambda: studio.build(pid(req)),
               "render": lambda: {"renders": studio.render(pid(req))},
               "watch": lambda: studio.watch_server(pid(req), b.get("budget")),
               "judge": lambda: studio.judge_server(pid(req)),
               "sources": lambda: studio.add_sources(pid(req), b.get("urls", []), b.get("rights", "unknown")),
               "automate": None}
        if kind not in fns:
            raise StudioError(f"unknown step {kind!r}")
        if kind == "automate":
            return studio.start_job(kind, pid(req), studio.automate, pid(req), b.get("platforms") or None)
        return studio.start_job(kind, pid(req), fns[kind])

    async def job_get(req):
        return studio.job(req.path_params["jid"])

    async def font(req):
        f = (Path(__file__).parent / "assets" / "fonts" / req.path_params["name"]).resolve()
        if f.parent.name != "fonts" or not f.is_file() or f.suffix != ".ttf":
            return Response(status_code=404)
        return FileResponse(f, media_type="font/ttf")

    async def perf(req):
        return studio.performance(req.query_params.get("format"))

    async def learn_now(req):
        return studio.learn(req.path_params["rid"].replace("__", "/"))

    async def safe_thumb(req):
        try:
            return await thumb(req)
        except StudioError as e:
            return JSONResponse({"error": str(e)}, status_code=404)

    routes = [
        Route("/", index),
        Route("/api/formats", guard(formats)),
        Route("/api/projects", guard(projects), methods=["GET", "POST"]),
        Route("/api/projects/{pid}", guard(project)),
        Route("/api/projects/{pid}/sources", guard(sources), methods=["POST"]),
        *[Route(f"/api/projects/{{pid}}/{n}", guard(step(n)), methods=["POST"])
          for n in ("analyse", "judge", "build", "render")],
        Route("/api/projects/{pid}/publish", guard(publish), methods=["POST"]),
        Route("/api/projects/{pid}/timeline/{i:int}", guard(tl)),
        Route("/api/projects/{pid}/timeline/{i:int}/alternatives", guard(alts)),
        Route("/api/projects/{pid}/timeline/{i:int}/edit", guard(edit), methods=["POST"]),
        Route("/api/projects/{pid}/timeline/{i:int}/reject", guard(reject), methods=["POST"]),
        Route("/api/projects/{pid}/thumb/{cid}", safe_thumb),
        Route("/media/{pid}/{path:path}", media),
        Route("/api/platforms", guard(plats)),
        Route("/api/voices", guard(voice_list)),
        Route("/api/connections", guard(conns)),
        Route("/api/connections/youtube/signin", guard(yt_signin), methods=["POST"]),
        Route("/api/connections/{name}", guard(conn_set), methods=["POST"]),
        Route("/api/connections/{name}/test", guard(conn_test), methods=["POST"]),
        Route("/api/doctor", guard(doctor)),
        Route("/api/publish-due", guard(due), methods=["POST"]),
        Route("/api/jobs/{jid}", guard(job_get)),
        Route("/api/projects/{pid}/research", guard(research), methods=["POST"]),
        Route("/api/projects/{pid}/narration", guard(narr), methods=["GET", "POST"]),
        Route("/api/projects/{pid}/script", guard(script), methods=["POST"]),
        Route("/api/projects/{pid}/estimate", guard(estimate)),
        Route("/api/projects/{pid}/jobs/{kind}", guard(job_start), methods=["POST"]),
        Route("/api/projects/{pid}/timeline/{i:int}/metadata", guard(meta), methods=["POST"]),
        Route("/fonts/{name}", font),
        Route("/api/performance", guard(perf)),
        Route("/api/learn/{rid}", guard(learn_now), methods=["POST"]),
    ]
    return Starlette(routes=routes)


def main() -> None:
    import uvicorn
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--data", default="./data")
    a = ap.parse_args()
    uvicorn.run(build_app(Studio(data_dir=Path(a.data))), host="127.0.0.1", port=a.port)


if __name__ == "__main__":
    main()
