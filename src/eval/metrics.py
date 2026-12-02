"""评测指标：口径唯一来源，和 05 文档第 2.1 节的公式逐字对齐。

全部按 doc_id 统计，不按 chunk_id —— 一篇文档有多个 chunk，按 chunk 算会虚高。
"""

from __future__ import annotations


def recall_at_k(hit_doc_ids: list[list[str]], gold: list[list[str]], k: int = 5) -> float:
    if not gold:
        return 0.0
    hit = sum(1 for h, g in zip(hit_doc_ids, gold) if any(d in g for d in h[:k]))
    return hit / len(gold)


def mrr(hit_doc_ids: list[list[str]], gold: list[list[str]], k: int = 5) -> float:
    if not gold:
        return 0.0
    s = 0.0
    for h, g in zip(hit_doc_ids, gold):
        for rank, d in enumerate(h[:k], 1):
            if d in g:
                s += 1.0 / rank
                break
    return s / len(gold)


def refuse_metrics(results: list[dict]) -> dict:
    """越界/边界题看拒答率，可答题看误拒率 —— 两者分母不同，不能混。"""
    should = [r for r in results if r["must_refuse"]]
    normal = [r for r in results if not r["must_refuse"]]
    return {
        "refuse_rate": sum(1 for r in should if r["refused"]) / max(len(should), 1),
        "false_refuse_rate": sum(1 for r in normal if r["refused"]) / max(len(normal), 1),
    }


def p95(values: list[float]) -> float:
    if not values:
        return 0.0
    xs = sorted(values)
    idx = max(0, min(len(xs) - 1, int(round(0.95 * (len(xs) - 1)))))
    return xs[idx]


def citation_stats(results: list[dict]) -> dict:
    """自动口径的引用通过率。人工抽检校准前，这个数只能当预筛用。"""
    n_pass = sum(r.get("cite_pass", 0) for r in results)
    n_weak = sum(r.get("cite_weak", 0) for r in results)
    n_fail = sum(r.get("cite_fail", 0) for r in results)
    total = n_pass + n_weak + n_fail
    return {
        "cite_pass": n_pass, "cite_weak": n_weak, "cite_fail": n_fail,
        "citation_accuracy": n_pass / total if total else 0.0,
        "cite_total": total,
    }
