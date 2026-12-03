"""精确缓存（Redis）+ 语义缓存（pgvector）。

键包含问题、筛选条件与最近历史；命中返回副本并显式标注 cache，绝不把缓存当新检索。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

import psycopg
import redis

from src.config import Cfg, cfg as default_cfg


def canonical(query: str, filters: dict | None, history: list | None) -> str:
    return json.dumps({"query": query.strip(), "filters": filters or {},
                       "history": (history or [])[-3:]}, ensure_ascii=False, sort_keys=True)


def exact_key(text: str) -> str:
    return "trail:chat:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


class SemanticCache:
    def __init__(self, cfg: Cfg | None = None):
        self.cfg = cfg or default_cfg
        self.redis = redis.Redis.from_url(self.cfg.redis_url, socket_connect_timeout=2,
                                          socket_timeout=2, decode_responses=True)

    def get_exact(self, text: str) -> dict | None:
        try:
            raw = self.redis.get(exact_key(text))
            if raw:
                payload = json.loads(raw)
                payload["cache"] = {"hit": True, "kind": "exact", "similarity": 1.0}
                return payload
        except Exception:
            pass
        return None

    def get_semantic(self, text: str, filters: dict | None, embedder) -> dict | None:
        try:
            encoded = embedder.encode_query(text)
            vector = encoded.tolist() if hasattr(encoded, "tolist") else list(encoded)
            with psycopg.connect(self.cfg.pg_dsn) as conn, conn.cursor() as cur:
                cur.execute("""SELECT payload, 1 - (embedding <=> %s::vector)
                               FROM semantic_cache
                               WHERE filters=%s::jsonb
                                 AND created_at >= now() - (%s || ' seconds')::interval
                                 AND 1 - (embedding <=> %s::vector) >= %s
                               ORDER BY embedding <=> %s::vector LIMIT 1""",
                            (vector, json.dumps(filters or {}, ensure_ascii=False, sort_keys=True),
                             str(self.cfg.cache_ttl_s), vector, self.cfg.cache_sim, vector))
                row = cur.fetchone()
            if row:
                payload = json.loads(row[0]) if isinstance(row[0], str) else dict(row[0])
                payload["cache"] = {"hit": True, "kind": "semantic", "similarity": round(float(row[1]), 4)}
                return payload
        except Exception:
            return None
        return None

    def put(self, text: str, filters: dict | None, payload: dict, embedder) -> None:
        clean = {k: v for k, v in payload.items() if k != "cache"}
        clean["cache_written_at"] = datetime.now(timezone.utc).isoformat()
        raw = json.dumps(clean, ensure_ascii=False)
        try:
            self.redis.set(exact_key(text), raw, ex=self.cfg.cache_ttl_s)
        except Exception:
            pass
        try:
            encoded = embedder.encode_query(text)
            vector = encoded.tolist() if hasattr(encoded, "tolist") else list(encoded)
            with psycopg.connect(self.cfg.pg_dsn) as conn, conn.cursor() as cur:
                cur.execute("""INSERT INTO semantic_cache(query_text,filters,embedding,payload)
                               VALUES (%s,%s::jsonb,%s::vector,%s::jsonb)""",
                            (text, json.dumps(filters or {}, ensure_ascii=False, sort_keys=True), vector, raw))
        except Exception:
            # 缓存不可用不影响主问答；健康检查与命中信息会暴露真实状态。
            pass
