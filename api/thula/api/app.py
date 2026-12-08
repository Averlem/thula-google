"""FastAPI application: includes every router listed in docs/api.md."""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from thula.api import routes_ask, routes_compiler, routes_intake, routes_letters
from thula.config import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(title="Thula API", version="0.1.0",
              description="Fair, explainable teacher placement. AI proposes; the Transfer Board decides.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class StripApiPrefix:
    """Firebase Hosting forwards /api/** to Cloud Run with the full path; serve the same routes under /api."""

    def __init__(self, inner) -> None:
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            path = scope.get("path", "")
            if path == "/api" or path.startswith("/api/"):
                scope = dict(scope, path=path[4:] or "/", root_path=scope.get("root_path", "") + "/api")
        await self.inner(scope, receive, send)


app.add_middleware(StripApiPrefix)


@app.get("/health")
def health() -> dict:
    s = settings()
    return {"ok": True, "mode": s.mode, "ai_live": s.ai_live}


for module in (routes_compiler, routes_letters, routes_intake, routes_ask):
    app.include_router(module.router)

try:  # core routers (orchestrator) are added as they land
    from thula.api import routes_core, routes_rules  # noqa: E402

    app.include_router(routes_core.router)
    app.include_router(routes_rules.router)
except ImportError:  # pragma: no cover - during bootstrap only
    pass
