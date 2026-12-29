import asyncio
import hashlib
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
from collections import deque
from pathlib import Path
from typing import Literal
from uuid import uuid4

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app.answer import investigate
from app.documents import DOCX, PDF, read_document
from app.retrieval import embed
from app.store import Store, parse

log = logging.getLogger("uvicorn.error")
LIMIT = 5 * 1024 * 1024


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    mode: Literal["keyword", "hybrid", "graph", "agent"] = "hybrid"
    question: str = Field(min_length=1, max_length=500)


def create_app():
    data = Path(os.getenv("GENFLOW_DATA", "data"))
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    keys = os.environ.get("GENFLOW_KEYS", "").split(",")
    if any(not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", key) for key in keys):
        raise RuntimeError(
            "Set GENFLOW_KEYS to comma-separated random keys of at least 32 URL-safe characters."
        )
    stores = {
        hashlib.sha256(key.encode()).digest(): Store(
            data / (hashlib.sha256(key.encode()).hexdigest() + ".db")
        )
        for key in keys
    }
    model = os.getenv("GENFLOW_MODEL", "")
    embedding = os.getenv("GENFLOW_EMBED", "")
    parsing = asyncio.Semaphore(2)
    locks = {store: asyncio.Lock() for store in stores.values()}
    url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
    app = FastAPI(
        title="GenFlow",
        version="2.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    windows = {key: deque() for key in stores}
    slots = threading.BoundedSemaphore(2)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        start = time.monotonic()
        rid = uuid4().hex

        async def dispatch():
            if request.url.path.startswith("/api/"):
                token = request.headers.get("authorization", "")
                digest = hashlib.sha256(token.removeprefix("Bearer ").encode()).digest()
                key = next(
                    (k for k in stores if secrets.compare_digest(k, digest)), None
                )
                if not token.startswith("Bearer ") or key is None:
                    return JSONResponse({"detail": "Enter a valid workspace key."}, 401)
                request.state.store = stores[key]
                window = windows[key]
                while window and window[0] < start - 60:
                    window.popleft()
                if len(window) >= 60:
                    return JSONResponse(
                        {"detail": "Too many requests. Retry in a minute."},
                        429,
                        headers={"Retry-After": "60"},
                    )
                window.append(start)
                if request.method == "POST":
                    size = request.headers.get("content-length", "")
                    if (
                        not size.isascii()
                        or not size.isdigit()
                        or len(size) > 10
                        or "transfer-encoding" in request.headers
                    ):
                        return JSONResponse({"detail": "Content-Length required."}, 411)
                    if int(size) > (LIMIT if request.url.path == "/api/chat" else 4096):
                        return JSONResponse({"detail": "Request too large."}, 413)
            return await call_next(request)

        response = await dispatch()
        response.headers.update(
            {
                "X-Request-ID": rid,
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
            }
        )
        log.info(
            "request_id=%s status=%s duration_ms=%.1f",
            rid,
            response.status_code,
            (time.monotonic() - start) * 1000,
        )
        return response

    @app.exception_handler(sqlite3.Error)
    async def storage_error(request, exc):
        return JSONResponse({"detail": "Storage unavailable."}, 503)

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.get("/readyz")
    def ready():
        for store in stores.values():
            store.status()
        return {"status": "ready"}

    @app.get("/api/chat")
    def status(request: Request):
        return {
            **request.state.store.status(),
            "model": model or None,
            "embedding": embedding or None,
        }

    @app.post("/api/chat")
    async def upload(request: Request):
        mime = request.headers.get("content-type", "").split(";")[0].strip().lower()
        kind = {"text/plain": "WhatsApp export", PDF: "PDF", DOCX: "DOCX"}.get(mime)
        if not kind:
            raise HTTPException(415, "Choose a WhatsApp TXT, PDF or DOCX file.")
        raw = await request.body()
        try:
            if mime == "text/plain":
                rows = await run_in_threadpool(parse, raw.decode("utf-8-sig"))
            else:
                async with parsing:
                    rows = await run_in_threadpool(read_document, raw, kind)
        except UnicodeDecodeError:
            raise HTTPException(422, "Expected UTF-8 text.") from None
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        store = request.state.store
        if locks[store].locked():
            raise HTTPException(409, "Import already in progress.")
        async with locks[store]:
            vectors = []
            if embedding:
                try:
                    vectors = await run_in_threadpool(
                        embed, [b[:1500] for _, _, b in rows], embedding, url
                    )
                except (httpx.HTTPError, ValueError, KeyError, TypeError):
                    log.warning("embedding_unavailable")
            await run_in_threadpool(store.replace, kind, rows, vectors, embedding)
            return {"name": kind, "total": len(rows), "vectors": len(vectors)}

    @app.delete("/api/chat")
    async def clear(request: Request):
        store = request.state.store
        async with locks[store]:
            await run_in_threadpool(store.replace, "", [])
        return {"total": 0}

    @app.post("/api/search")
    @app.post("/api/ask")
    def ask(request: Request, body: Question):
        if not slots.acquire(blocking=False):
            raise HTTPException(503, "Busy. Retry shortly.")
        try:
            return investigate(
                request.state.store,
                body.question,
                body.mode,
                model,
                embedding,
                url,
                request.url.path == "/api/search",
            )
        finally:
            slots.release()

    app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True))
    return app


if __name__ == "__main__":
    import uvicorn

    if not os.getenv("GENFLOW_KEYS"):
        folder = Path(os.getenv("GENFLOW_DATA", "data"))
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        keyfile = folder / ".local-key"
        if not keyfile.exists():
            with open(keyfile, "x", opener=lambda p, f: os.open(p, f, 0o600)) as f:
                f.write(secrets.token_urlsafe(32))
        os.environ["GENFLOW_KEYS"] = keyfile.read_text().strip()
        print(f"Workspace key saved to {keyfile.resolve()}", flush=True)
    uvicorn.run(
        create_app(),
        host="127.0.0.1",
        port=int(os.getenv("PORT", "8765")),
        access_log=False,
    )
