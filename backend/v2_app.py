"""Slim FastAPI entrypoint for the LADIP Avishkaar v2 API.

Mounts only ``src.api_v2.router`` (evaluate, health, OCR strip scan, and
hybrid voice endpoints) — skips the legacy Streamlit/PDF/auth.db/FAERS
surface in ``src.api``.

Run with:
    uvicorn backend.v2_app:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from src.api_v2 import install_validation_handler, router as v2_router
from src.config import CORS_ALLOW_ORIGINS, ENGINE_VERSION

app = FastAPI(
    title="LADIP v2 Clinical Decision Support API",
    version=ENGINE_VERSION,
    description=(
        "Slim v2 REST API for drug interaction evaluation, offline strip-scan "
        "OCR, and deterministic bilingual (en-IN / te-IN) voice support."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ALLOW_ORIGINS,
    allow_credentials=bool(CORS_ALLOW_ORIGINS),
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["X-Voice-Provider", "X-Elapsed-Ms", "X-Cache"],
)

app.include_router(v2_router)
install_validation_handler(app)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def root_status() -> str:
    """Minimal status landing page (suitable for Hugging Face Spaces)."""
    return (
        "<!doctype html><html lang='en'><head>"
        "<meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>LADIP v2 API</title>"
        "<style>"
        "body{font-family:system-ui,-apple-system,sans-serif;max-width:640px;"
        "margin:3rem auto;padding:0 1.25rem;color:#111;line-height:1.5}"
        "code{background:#f3f4f6;padding:.1rem .35rem;border-radius:4px}"
        "a{color:#0b57d0;text-decoration:none}a:hover{text-decoration:underline}"
        "</style></head><body>"
        "<h1>LADIP v2 API</h1>"
        f"<p>Engine version: <code>{ENGINE_VERSION}</code></p>"
        "<p>Clinical decision support for synthetic demo use only — not a "
        "substitute for clinical judgment.</p>"
        "<ul>"
        "<li><a href='/api/v1/health'>/api/v1/health</a></li>"
        "<li><a href='/api/v1/demo/scan-health'>/api/v1/demo/scan-health</a></li>"
        "<li><a href='/api/v1/demo/voice-health'>/api/v1/demo/voice-health</a></li>"
        "<li><a href='/docs'>/docs</a> (OpenAPI)</li>"
        "</ul></body></html>"
    )


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run("backend.v2_app:app", host="0.0.0.0", port=port)
