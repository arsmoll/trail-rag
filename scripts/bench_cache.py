"""同进程缓存 A/B：冷查询 → 精确命中 → 语义命中。输出真实延迟与命中类型。"""
import json
import time
from pathlib import Path

import psycopg
from fastapi.testclient import TestClient

from src.api import main as api
from src.cache.semantic import canonical, exact_key
from src.config import cfg

ROOT = Path(__file__).resolve().parents[1]


def main():
    api.services()  # 冷启动不计入任何一次问答
    cache = api.SemanticCache(cfg)
    queries = ["玛丁图背包容量多少", "玛丁图背包容量多少", "玛丁图背包容量是多少"]
    for q in set(queries):
        text = canonical(q, {}, [])
        try:
            cache.redis.delete(exact_key(text))
        except Exception:
            pass
    with psycopg.connect(cfg.pg_dsn) as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM semantic_cache WHERE query_text LIKE %s", ('%玛丁图背包容量%',))
    client = TestClient(api.app)
    rows = []
    for q in queries:
        t = time.time()
        r = client.post("/api/chat", json={"query": q, "history": [], "filters": {}})
        data = r.json()
        row = {"query": q, "status": r.status_code, "latency_ms": round((time.time() - t) * 1000, 1),
               "cache": data.get("cache"), "answer_prefix": data.get("answer", "")[:100]}
        rows.append(row)
        print(row)
    assert rows[0]["cache"]["hit"] is False
    assert rows[1]["cache"]["kind"] == "exact"
    assert rows[2]["cache"]["kind"] == "semantic"
    out = ROOT / "results" / "cache_ab.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
