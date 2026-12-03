"""评测跑批：一个配置跑一遍评测集，输出逐条明细 + 汇总 + 分层。

    python -m src.eval.run_eval --config C4 --out results/C4_run1.json
    python -m src.eval.run_eval --config C4 --by-type

纪律（05 文档 4.4）：温度 0、缓存关、索引定版、串行。这里逐条串行跑，不并发。
"""

from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict
from pathlib import Path

from src.config import cfg as default_cfg
from src.eval import metrics as M
from src.generation.llm import OpenAICompatLLM
from src.generation.pipeline import answer_question
from src.retrieval.search import Retriever
from src.retrieval.rewrite import dual_search, rewrite_query


def load_cases(path: Path) -> list[dict]:
    cases = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                cases.append(json.loads(line))
    return cases


def run(config: str = "C4", eval_path: str = "data/eval/eval_set_v0.1.jsonl",
        out: str | None = None, by_type: bool = False, limit: int | None = None,
        quiet: bool = False, only_types: str | None = None, only_ids: str | None = None) -> dict:
    cfg = default_cfg.with_preset(config)
    cases = load_cases(Path(eval_path))
    if only_types:
        allowed = set(only_types.split(","))
        cases = [c for c in cases if c["type"] in allowed]
    if only_ids:
        allowed_ids = set(only_ids.split(","))
        cases = [c for c in cases if c["id"] in allowed_ids]
    if limit:
        cases = cases[:limit]

    retriever = Retriever(cfg)
    # 冷启动（加载 bge-m3 + reranker）实测 80–90s，不计入任何一题的延迟
    warm = retriever.warmup()
    if not quiet:
        print(f"[warmup] 模型预热 {warm['total_ms'] / 1000:.1f}s"
              f"（embed {warm['embed_ms']}ms / rerank {warm['rerank_ms']}ms）", flush=True)
    llm = OpenAICompatLLM(cfg)
    results: list[dict] = []
    t_all = time.time()

    for i, c in enumerate(cases, 1):
        t0 = time.time()
        rewritten = c["question"]
        if c["type"] == "spec":
            # 参数题不需要为 doc Recall 白跑一次向量检索；命中行由 spec_ok 单独评价。
            hits = []
            ans = answer_question(c["question"], cfg=cfg, llm=llm, retriever=retriever,
                                  trace=False, hits=hits)
        elif c["type"] == "colloquial":
            rewritten = rewrite_query(c["question"], c.get("history"), llm)
            hits, _ = dual_search(c["question"], rewritten, retriever, None, cfg)
            # 用独立完整问题生成；原问已在双路检索中保留，改写错时仍有兜底。
            ans = answer_question(rewritten, cfg=cfg, llm=llm, retriever=retriever,
                                  trace=False, hits=hits)
        else:
            hits, _ = retriever.search(c["question"], None, cfg)
            ans = answer_question(c["question"], cfg=cfg, llm=llm, retriever=retriever,
                                  trace=False, hits=hits)
        hit_docs = [h.doc_id for h in hits]
        latency = (time.time() - t0) * 1000

        cite = {"pass": 0, "weak": 0, "fail": 0}
        # 校验结果随 Answer 返回，不再二次跑重排（那会让每条用例多花一倍重排时间）
        for x in ans.citations:
            if x.verdict in cite:
                cite[x.verdict] += 1

        usage = getattr(llm, "last_usage", {}) or {}
        spec_ok = None
        if c["type"] == "spec":
            text = ans.answer or ""
            spec_ok = (all(model in text for model in c.get("gold_specs", []))
                       and (bool(c.get("gold_gap")) or
                            all(f"{field}=" in text for field in c.get("spec_fields", [])))
                       and ("来源：" in text)
                       and (not c.get("gold_gap") or c["gold_gap"] in text))
        results.append({
            "id": c["id"], "type": c["type"], "question": c["question"],
            "gold_docs": c["gold_docs"], "must_refuse": c["must_refuse"],
            "boundary_kind": c.get("boundary_kind", ""),
            "hit_docs": hit_docs, "top5": hit_docs[:5],
            # 保留逐条分数，离线做拒答阈值扫描用（05 文档第 6 节）
            "hit_scores": [{"doc_id": h.doc_id, "vec": round(h.vec_score, 4),
                            "rerank": round(h.rerank_score, 4)} for h in hits],
            "refused": ans.refuse, "refuse_reason": ans.refuse_reason or "",
            # 存答案正文（截断）用于 badcase 归类，不存全量以免结果文件过大
            "answer": "" if ans.refuse else (ans.answer if c["type"] == "spec" else ans.answer[:500]),
            "rewritten": rewritten, "rewritten_gold": c.get("rewritten_question", ""),
            "gold_specs": c.get("gold_specs", []), "spec_ok": spec_ok,
            "degraded": ans.degraded, "confidence": ans.confidence,
            "cite_pass": cite["pass"], "cite_weak": cite["weak"], "cite_fail": cite["fail"],
            "latency_ms": round(latency, 1),
            "tokens": (usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0)),
        })
        if not quiet:
            mark = "拒" if ans.refuse else f"{cite['pass']}p/{cite['fail']}f"
            print(f"[{i:3d}/{len(cases)}] {c['id']} {c['type'][:10]:10s} {mark:8s} {c['question'][:34]}")

    answerable = [r for r in results if r["gold_docs"]]
    summary = {
        "config": config,
        "eval_set": eval_path,
        "n": len(results),
        "recall@5": round(M.recall_at_k([r["top5"] for r in answerable],
                                        [r["gold_docs"] for r in answerable]), 4),
        "mrr@5": round(M.mrr([r["top5"] for r in answerable],
                             [r["gold_docs"] for r in answerable]), 4),
        **{k: round(v, 4) for k, v in M.refuse_metrics(results).items()},
        **{k: (round(v, 4) if isinstance(v, float) else v)
           for k, v in M.citation_stats(results).items()},
        **{k: (round(v, 4) if isinstance(v, float) else v)
           for k, v in M.spec_stats(results).items()},
        "p95_latency_ms": round(M.p95([r["latency_ms"] for r in results]), 1),
        "avg_tokens": round(sum(r["tokens"] for r in results) / max(len(results), 1), 1),
        "elapsed_s": round(time.time() - t_all, 1),
    }

    if by_type:
        groups: dict[str, list[dict]] = defaultdict(list)
        for r in results:
            groups[r["type"]].append(r)
        summary["by_type"] = {}
        for t, rs in groups.items():
            g = [r for r in rs if r["gold_docs"]]
            summary["by_type"][t] = {
                "n": len(rs),
                "recall@5": round(M.recall_at_k([r["top5"] for r in g], [r["gold_docs"] for r in g]), 4) if g else None,
                "citation_accuracy": round(M.citation_stats(rs)["citation_accuracy"], 4),
                "refused": sum(1 for r in rs if r["refused"]),
                "spec_accuracy": round(M.spec_stats(rs)["spec_accuracy"], 4) if t == "spec" else None,
            }

    payload = {"summary": summary, "results": results}
    if out:
        p = Path(out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n已写入 {p}")

    print("\n=== 汇总 ===")
    for k, v in summary.items():
        if k != "by_type":
            print(f"{k:24s} {v}")
    if by_type:
        print("\n=== 分层 ===")
        for t, s in summary["by_type"].items():
            print(f"{t:14s} n={s['n']:3d} recall@5={s['recall@5']} "
                  f"cite_acc={s['citation_accuracy']} refused={s['refused']}")
    return payload


if __name__ == "__main__":
    import torch

    # 4 物理核，默认开 8 线程会互相抢核；定死 4 线程测量才稳定
    torch.set_num_threads(4)
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="C4")
    ap.add_argument("--eval", dest="eval_path", default="data/eval/eval_set_v1.0.jsonl")
    ap.add_argument("--out", default=None)
    ap.add_argument("--by-type", action="store_true")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--only-types", default=None, help="如 spec,colloquial")
    ap.add_argument("--only-ids", default=None, help="如 E113,E128，用于 badcase 回归")
    args = ap.parse_args()
    run(args.config, args.eval_path, args.out, args.by_type, args.limit, args.quiet,
        args.only_types, args.only_ids)
