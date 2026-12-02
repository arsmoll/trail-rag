"""FastAPI 入口（Step 0 只提供 /api/health，链路在后续 Step 接入）。"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import JSONResponse

import psycopg
import redis

from src.config import cfg

app = FastAPI(title="TrailRAG", version="0.1.0")


def _db_status() -> dict:
    try:
        with psycopg.connect(cfg.pg_dsn, connect_timeout=3) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
                row = cur.fetchone()
                cur.execute("SELECT count(*) FROM chunks")
                chunks = cur.fetchone()[0]
        return {"ok": True, "pgvector": row[0] if row else None, "chunks": chunks}
    except Exception as exc:  # noqa: BLE001 - 健康检查要吞掉所有异常并如实上报
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:150]}"}


def _redis_status() -> dict:
    try:
        client = redis.Redis.from_url(cfg.redis_url, socket_connect_timeout=3)
        client.ping()
        return {"ok": True}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:150]}"}


@app.get("/api/health")
def health() -> JSONResponse:
    db = _db_status()
    cache = _redis_status()
    payload = {
        "db": db,
        "redis": cache,
        "model": {"llm_mode": cfg.llm_mode, "llm_model": cfg.llm_model,
                  "embed_model": cfg.embed_model, "rerank_model": cfg.rerank_model},
    }
    status = 200 if (db["ok"] and cache["ok"]) else 503
    return JSONResponse(payload, status_code=status)
