"""检索内部拆段计时：embed / 向量 SQL / BM25 / 取回父块 / 重排。

用法：python scripts/profile_retrieval.py [题数]
写 results/profile_retrieval.json。
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psycopg  # noqa: E402

from src.config import cfg  # noqa: E402
from src.retrieval.search import Retriever, _COLS  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
QS = ["格聂牧场八月的夜里大概多少度？", "穿篮球鞋去格聂走碎石垭口行不行？",
      "同一个睡袋，为什么在武功山够用、在格聂不够？", "南太行的雾和风是全天持续还是阵发？",
      "三条线到起点分别怎么去？", "三条线夜里的体感温度差多少？"]


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else len(QS)
    r = Retriever(cfg)
    _ = r.reranker  # 预热，避免把首次加载算进检索耗时
    rows = []
    for q in QS[:n]:
        t = {}
        s = time.time(); qv = r.embedder.encode_query(q); t["embed_ms"] = int((time.time() - s) * 1000)

        s = time.time()
        with psycopg.connect(cfg.pg_dsn) as conn, conn.cursor() as cur:
            cur.execute("SELECT c.id, 1-(c.embedding <=> %s::vector) AS score FROM chunks c "
                        "ORDER BY c.embedding <=> %s::vector LIMIT %s", (qv.tolist(), qv.tolist(), cfg.top_k_vec))
            vec = [(i, float(sc)) for i, sc in cur.fetchall()]
        t["vec_sql_ms"] = int((time.time() - s) * 1000)

        s = time.time(); bm = r.bm25_search(q); t["bm25_ms"] = int((time.time() - s) * 1000)
        fused = r.rrf(vec, bm, cfg.rrf_k)

        s = time.time()
        with psycopg.connect(cfg.pg_dsn) as conn, conn.cursor() as cur:
            cur.execute(f"SELECT {_COLS} FROM chunks c JOIN parents p ON p.id=c.parent_id WHERE c.id = ANY(%s)",
                        ([c for c, _ in fused],))
            fetched = cur.fetchall()
        t["fetch_ms"] = int((time.time() - s) * 1000)
        t["fetched"] = len(fetched)

        cand = fused[: cfg.rerank_pool]
        metas = {row[0]: row[4] for row in fetched}
        texts = [metas[cid].get("embed_text") or "" for cid, _ in cand]
        t["cand_chars"] = sum(len(x) for x in texts)
        s = time.time()
        r.reranker.predict([(q, x) for x in texts])
        t["rerank_ms"] = int((time.time() - s) * 1000)
        t["per_pair_ms"] = round(t["rerank_ms"] / max(1, len(cand)), 1)

        rows.append({"q": q, **t})
        print(f"embed={t['embed_ms']:4d} vec={t['vec_sql_ms']:4d} bm25={t['bm25_ms']:4d} "
              f"fetch={t['fetch_ms']:4d}({t['fetched']}行) rerank={t['rerank_ms']:5d}"
              f"({t['per_pair_ms']}ms/对, {t['cand_chars']}字)  {q[:20]}")

    keys = ["embed_ms", "vec_sql_ms", "bm25_ms", "fetch_ms", "rerank_ms"]
    agg = {k: round(statistics.mean([r[k] for r in rows]), 1) for k in keys}
    # 冷启动后的第 2 题起算，剔掉首题抖动
    warm = rows[1:] or rows
    agg["warm_mean_total"] = round(statistics.mean([sum(r[k] for k in keys) for r in warm]), 1)
    tot = sum(agg[k] for k in keys)
    agg["share"] = {k: f"{agg[k] / tot:.0%}" for k in keys}
    print("\n均值:", agg)
    (ROOT / "results" / "profile_retrieval.json").write_text(
        json.dumps({"summary": agg, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
