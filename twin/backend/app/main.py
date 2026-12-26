"""Pushkaralu Digital Twin – PoC web portal (FastAPI)."""
import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import seed
from .api import admin, core, operations, planning, post, v23, opendata, video, agents, poc, inbox as inbox_api, metafusion as mf_api, terrain3d, frs as frs_api
from .config import FRONTEND_DIST
from .engine.loop import engine

logging.basicConfig(level=os.environ.get("PDT_LOG", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("pdt")


@asynccontextmanager
async def lifespan(app):
    created = seed.seed_database()
    log.info("database %s", ("seeded – " + ("real OSM / Overture base, indicative zones" if seed.use_real_geometry() else "synthetic twin")) if created else "loaded")
    engine.start()
    log.info("engine started at sim time %s (forecast: %s)", engine.world.iso(), engine.forecaster.engine)
    from .services import inbox
    inbox.startup(lambda: engine.world)          # data folders: read in the background, then used everywhere
    log.info("data folders: %s", inbox.ROOT)
    task = asyncio.create_task(engine.run())
    yield
    task.cancel()
    from .services import videova
    videova.stop()


app = FastAPI(title="Pushkaralu Digital Twin PoC", version="1.0.0", lifespan=lifespan,
              description="Open-source digital twin portal for Rajamahendravaram–Kovvur Pushkaralu (EoI PoC). All live feeds simulated (SIM).")
from fastapi.middleware.gzip import GZipMiddleware
app.add_middleware(GZipMiddleware, minimum_size=2048)   # real base layers are a few MB of GeoJSON
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(Exception)
async def _unexpected(request, exc):
    """Unexpected errors: full details in the server log, a plain message on screen."""
    log.exception("unexpected error on %s %s", request.method, request.url.path)
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=500, content={"detail": "Something went wrong. Please try again; if it keeps happening, contact the administrator."})
for r in (core.router, operations.router, planning.router, admin.router, post.router, v23.router, opendata.router, video.router, agents.router, poc.router, inbox_api.router, mf_api.router, terrain3d.router, frs_api.router):
    app.include_router(r)


@app.exception_handler(ValueError)
async def value_error(request: Request, exc: ValueError):
    return JSONResponse({"detail": str(exc)}, status_code=400)


@app.exception_handler(KeyError)
async def key_error(request: Request, exc: KeyError):
    return JSONResponse({"detail": f"Not found: {exc}"}, status_code=404)


@app.exception_handler(PermissionError)
async def perm_error(request: Request, exc: PermissionError):
    return JSONResponse({"detail": str(exc)}, status_code=403)


@app.get("/api/health")
async def health():
    w = engine.world
    return {"status": "ok", "sim_time": w.iso() if w else None, "tick": w.tick_n if w else None, "tick_ms": engine.last_tick_ms,
            "clients": len(engine.clients), "build": seed.SEED_VERSION, "base": _base(w)}


def _base(w):
    b = (w.d.get("base_meta") or {}).get("base") if w else None
    return (b or {}).get("geometry", "synthetic")


if os.path.isdir(FRONTEND_DIST):
    app.mount("/assets", StaticFiles(directory=os.path.join(FRONTEND_DIST, "assets")), name="assets")

    @app.get("/{path:path}")
    async def spa(path: str):
        f = os.path.join(FRONTEND_DIST, path)
        if path and os.path.isfile(f):
            return FileResponse(f)
        # the page itself is always checked again, so a new build shows at once (its assets have new names)
        return FileResponse(os.path.join(FRONTEND_DIST, "index.html"), headers={"Cache-Control": "no-cache"})
