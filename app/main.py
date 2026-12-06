"""FastAPI application factory."""
from __future__ import annotations

from fastapi import FastAPI

from app.api import admin, public
from app.errors import install_error_handlers


def create_app() -> FastAPI:
    app = FastAPI(
        title="Podcast hosting mode service",
        description="Site level and episode level hosting mode switching for a member space platform.",
        version="1.0.0",
    )
    install_error_handlers(app)
    app.include_router(public.router)
    app.include_router(admin.router)

    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
