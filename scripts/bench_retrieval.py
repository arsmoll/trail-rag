"""检索侧基准：只测召回质量与耗时，不调 LLM。

    python -m scripts.bench_retrieval --n 24 --pools 20,12,10

同一批问题上比较不同 rerank 候选池的 Recall@5 / MRR / 平均耗时。
嵌入与 BM25 只算一次，避免把向量化成本重复计进每个池子。
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from src.config import cfg as default_cfg
from src.eval.metrics import mrr, recall_at_k
from src.eval.run_eval import load_cases
from src.retrieval.search import Retriever


def run(n: int, pools: list[int], eval_path: str) -> dict:
    cfg = default_cfg
    r = Retriever(cfg)
    cases_all = [c for c in load_cases(Path(eval_path)) if c["gold_docs"] and c["type"] != "boundary"]
    # 按等距抽样覆盖三条路线与 multi_hop，避免只测到最前面的格聂 fact 题（那批题 recall 已饱和）
    stride = max(1, len(cases_all) // n)
    cases = cases_all[::stride][:n]

    results = {p: {"top5": [], "gold": [], "ms": []} for p in pools}
    t0 = time.time()

    for i, c in enumerate(cases, 1):
        q = c["question"]
        t = time.time()
        vec = r.vec_search(q, None)
        bm = r.bm25_search(q, None)
        fused = r.rrf(vec, bm, cfg.rrf_k)
        rows = r._fetch_chunks([cid for cid, _ in fused])
        base_ms = (time.time() - t) * 1000

        for p in pools:
            cand = fused[:p]
            t = time.time()
            if cfg.use_rerank and cand:
                pairs = [(q, rows[cid]["meta"].get("embed_text") or rows[cid]["content"])
                         for cid, _ in cand]
                scores = r.reranker.predict(pairs)
                cand = sorted(((cid, float(s)) for (cid, _), s in zip(cand, scores)), key=lambda x: -x[1])
            ranked = [rows[cid]["doc_id"] for cid, _ in cand[: cfg.rerank_top_n]]
            ms = (time.time() - t) * 1000
            results[p]["top5"].append(ranked)
            results[p]["gold"].append(c["gold_docs"])
            results[p]["ms"].append(ms + base_ms)

        print(f"[{i:3d}/{len(cases)}] {c['id']}  " +
              "  ".join(f"pool{p}: {results[p]['ms'][-1]/1000:.1f}s" for p in pools))

    summary = {}
    for p in pools:
        x = results[p]
        summary[f"pool_{p}"] = {
            "n": len(x["gold"]),
            "recall@5": round(recall_at_k(x["top5"], x["gold"]), 4),
            "mrr@5": round(mrr(x["top5"], x["gold"]), 4),
            "avg_s": round(sum(x["ms"]) / len(x["ms"]) / 1000, 2),
        }
    summary["elapsed_s"] = round(time.time() - t0, 1)
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=24)
    ap.add_argument("--pools", default="20,12,10")
    ap.add_argument("--eval", dest="eval_path", default="data/eval/eval_set_v0.1.jsonl")
    ap.add_argument("--out", default="results/bench_retrieval.json")
    a = ap.parse_args()
    pools = [int(x) for x in a.pools.split(",")]
    import torch
    torch.set_num_threads(4)
    s = run(a.n, pools, a.eval_path)
    print(json.dumps(s, ensure_ascii=False, indent=2))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
