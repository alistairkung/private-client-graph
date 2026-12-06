"""Railway demonstration service for the Observatory, without database access."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .observatory import observatory_router

DIST = Path(__file__).resolve().parents[2] / "web" / "dist"
PCG = "https://private-client-graph-production.up.railway.app"

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(observatory_router())


@app.get("/health")
def health() -> dict[str, str]:
    if not (DIST / "index.html").is_file():
        raise HTTPException(status_code=503, detail="Frontend build unavailable")
    return {"status": "ok"}


@app.get("/")
def home() -> RedirectResponse:
    return RedirectResponse("/rsi-observatory")


@app.get("/rsi-observatory")
@app.get("/rsi-observatory/")
def observatory() -> FileResponse:
    return FileResponse(DIST / "index.html")


@app.get("/research-results")
def research() -> RedirectResponse:
    return RedirectResponse(f"{PCG}/research-results")


@app.get("/app")
def practitioner() -> RedirectResponse:
    return RedirectResponse(f"{PCG}/app")


app.mount("/assets", StaticFiles(directory=DIST / "assets", check_dir=False), name="assets")
