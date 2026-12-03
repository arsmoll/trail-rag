"""TrailRAG FastAPI：健康检查、同步问答、SSE 问答、原文定位与内置演示页。"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import psycopg
import redis
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from src.cache.semantic import SemanticCache, canonical
from src.config import cfg
from src.models import Answer

ROOT = Path(__file__).resolve().parents[2]
app = FastAPI(title="TrailRAG", version="1.0.0")
_lock = threading.Lock()
_retriever = None
_llm = None


class ChatRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    history: list[dict] = Field(default_factory=list, max_length=6)
    filters: dict = Field(default_factory=dict)


def services():
    global _retriever, _llm
    # 延迟加载 torch：轻量核心容器可运行 health/docs；本机完整模式才加载模型。
    from src.generation.llm import OpenAICompatLLM
    from src.retrieval.search import Retriever
    if _retriever is None:
        _retriever = Retriever(cfg)
        _retriever.warmup()
    if _llm is None:
        _llm = OpenAICompatLLM(cfg)
    return _retriever, _llm


def _db_status() -> dict:
    try:
        with psycopg.connect(cfg.pg_dsn, connect_timeout=3) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
                row = cur.fetchone()
                cur.execute("SELECT count(*) FROM chunks")
                chunks = cur.fetchone()[0]
                cur.execute("SELECT count(*) FROM gear_specs")
                specs = cur.fetchone()[0]
        return {"ok": True, "pgvector": row[0] if row else None,
                "chunks": chunks, "gear_specs": specs}
    except Exception as exc:  # 健康检查如实上报，不影响错误体可读性
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:150]}"}


def _redis_status() -> dict:
    try:
        client = redis.Redis.from_url(cfg.redis_url, socket_connect_timeout=3)
        client.ping()
        return {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:150]}"}


@app.get("/api/health")
def health() -> JSONResponse:
    db = _db_status()
    cache = _redis_status()
    payload = {"db": db, "redis": cache,
               "model": {"llm_mode": cfg.llm_mode, "llm_model": cfg.llm_model,
                         "embed_model": cfg.embed_model, "rerank_model": cfg.rerank_model}}
    return JSONResponse(payload, status_code=200 if db["ok"] and cache["ok"] else 503)


def _evidence_details(answer: Answer) -> list[dict]:
    """Answer 只带 doc_id 时补标题/来源；spec 证据直接显示参数表。"""
    ids = [e.get("doc_id") for e in answer.evidence if e.get("doc_id")]
    details = {}
    if ids:
        try:
            with psycopg.connect(cfg.pg_dsn) as conn, conn.cursor() as cur:
                cur.execute("""SELECT DISTINCT ON (doc_id) doc_id, meta->>'title', meta->>'route',
                                      meta->>'season', meta->>'source_url', content
                               FROM parents WHERE doc_id = ANY(%s) ORDER BY doc_id,id""", (ids,))
                for row in cur.fetchall():
                    details[row[0]] = {"doc_id": row[0], "title": row[1], "route": row[2],
                                       "season": row[3], "source_url": row[4],
                                       "excerpt": (row[5] or "")[:500]}
        except Exception:
            details = {}
    result = []
    by_doc = {}
    for i, evidence in enumerate(answer.evidence, 1):
        doc_id = evidence.get("doc_id")
        item = dict(details.get(doc_id, evidence))
        if doc_id and doc_id in by_doc:
            # 同一篇文档的多个片段合并成一张卡：否则证据区会出现三条一模一样的原文，
            # 引用编号 [1][2][3] 仍全部有效，只是指向同一篇。
            by_doc[doc_id]["indices"].append(i)
            continue
        item["index"] = i
        item["indices"] = [i]
        result.append(item)
        if doc_id:
            by_doc[doc_id] = item
    return result


def _payload(answer: Answer, latency_ms: int) -> dict:
    return {"answer": answer.answer, "refused": answer.refuse,
            "refuse_reason": answer.refuse_reason, "confidence": answer.confidence,
            "uncertainty": answer.uncertainty, "degraded": answer.degraded,
            "evidence": _evidence_details(answer), "latency_ms": latency_ms,
            "trace_id": answer.trace_id}


def _answer(req: ChatRequest) -> tuple[Answer, int]:
    from src.generation.pipeline import answer_question
    retriever, llm = services()
    start = time.time()
    # CPU 重排与共享模型在本机并发会互相抢内存，串行保证演示稳定。
    with _lock:
        answer = answer_question(req.query, flt=req.filters or None, history=req.history,
                                 llm=llm, retriever=retriever)
    return answer, int((time.time() - start) * 1000)


def _cached_payload(req: ChatRequest) -> dict:
    start = time.time()
    cache = SemanticCache(cfg)
    text = canonical(req.query, req.filters, req.history)
    if cfg.cache_enabled:
        hit = cache.get_exact(text)
        if hit:
            hit["latency_ms"] = int((time.time() - start) * 1000)
            return hit
    retriever = services()[0] if cfg.cache_enabled else None
    if cfg.cache_enabled:
        hit = cache.get_semantic(text, req.filters, retriever.embedder)
        if hit:
            hit["latency_ms"] = int((time.time() - start) * 1000)
            return hit
    answer, _ = _answer(req)
    payload = _payload(answer, int((time.time() - start) * 1000))
    payload["cache"] = {"hit": False, "kind": "none", "similarity": None}
    if cfg.cache_enabled:
        cache.put(text, req.filters, payload, retriever.embedder)
    return payload


@app.post("/api/chat")
def chat(req: ChatRequest) -> dict:
    return _cached_payload(req)


@app.post("/api/chat/stream")
def chat_stream(req: ChatRequest) -> StreamingResponse:
    def events():
        yield sse("retrieval", {"status": "start", "query": req.query})
        try:
            payload = _cached_payload(req)
            yield sse("evidence", {"items": payload["evidence"]})
            # 当前生成链先校验完整答案，再按小片推送；不是假装 LLM 原生逐 token。
            # 这样前端仍是一条 SSE 协议，后续换流式 LLM 不必改 UI。
            answer_text = payload["answer"]
            for i in range(0, len(answer_text), 12):
                yield sse("token", {"text": answer_text[i:i + 12]})
            yield sse("done", {k: v for k, v in payload.items() if k not in ("answer", "evidence")})
        except Exception as exc:
            yield sse("done", {"refused": True, "refuse_reason": "服务异常",
                               "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.get("/api/docs/{doc_id}")
def get_doc(doc_id: str) -> dict:
    with psycopg.connect(cfg.pg_dsn) as conn, conn.cursor() as cur:
        cur.execute("""SELECT doc_id, meta->>'title', meta->>'route', meta->>'season',
                              meta->>'source_url', string_agg(content, E'\n\n' ORDER BY id)
                       FROM parents WHERE doc_id=%s
                       GROUP BY doc_id,meta""", (doc_id,))
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="doc not found")
    return {"doc_id": row[0], "title": row[1], "route": row[2], "season": row[3],
            "source_url": row[4], "content": row[5]}


@app.get("/api/traces")
def list_traces(limit: int = 20) -> list[dict]:
    limit = max(1, min(limit, 100))
    with psycopg.connect(cfg.pg_dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT id,query,refused,refuse_reason,degraded,latency_ms,ts FROM traces ORDER BY id DESC LIMIT %s", (limit,))
        rows = cur.fetchall()
    return [{"id": r[0], "query": r[1], "refused": r[2], "refuse_reason": r[3],
             "degraded": r[4], "latency_ms": r[5], "created_at": r[6].isoformat()} for r in rows]


@app.get("/api/traces/{trace_id}")
def get_trace(trace_id: int) -> dict:
    with psycopg.connect(cfg.pg_dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT id,query,hits,answer,citations,refused,refuse_reason,degraded,latency_ms,ts FROM traces WHERE id=%s", (trace_id,))
        r = cur.fetchone()
    if not r:
        raise HTTPException(status_code=404, detail="trace not found")
    return {"id": r[0], "query": r[1], "hits": r[2], "answer": r[3], "citations": r[4],
            "refused": r[5], "refuse_reason": r[6], "degraded": r[7],
            "latency_ms": r[8], "created_at": r[9].isoformat()}


@app.get("/api/traces/{trace_id}/replay")
def replay_trace(trace_id: int) -> dict:
    """返回可复跑的原始问题与当时证据，不伪造一次新执行。"""
    trace = get_trace(trace_id)
    return {"mode": "recorded_replay", "query": trace["query"], "hits": trace["hits"],
            "answer": trace["answer"], "citations": trace["citations"],
            "note": "这是当时记录的回放；重新检索请把 query 提交到 /api/chat。"}


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(ROOT / "static" / "index.html")
