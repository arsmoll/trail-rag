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


GAP_PHRASES = ("没有记录", "未记录", "没有测量", "未测量", "没有实测", "未提供", "无法确认", "没有标注")


def refuse_metrics(results: list[dict]) -> dict:
    """拒答口径（v0.2 起）分三类分母，混在一起会把"诚实说没有记录"算成漏拒。

    - must_refuse：语料里连缺口篇都没有，唯一正确动作是拒答（贡嘎、稻城亚丁、珠峰、四姑娘山）。
    - gap_answer_ok：语料里有"某季节/某设施没有记录"的缺口篇，正确动作是回答并明确说没有记录
      （E081–E084）。它被回答了、且指出了缺口 → 记 pass；被拒 → 也算安全，但单独计数，
      因为它没把"这篇写了什么"告诉用户。
    - 其余（fact / multi_hop）：被拒就是误拒。
    """
    should = [r for r in results if r["must_refuse"]]
    normal = [r for r in results if not r["must_refuse"] and r.get("boundary_kind") != "gap_answer_ok"]
    gap = [r for r in results if r.get("boundary_kind") == "gap_answer_ok"]
    gap_ok = [r for r in gap if not r["refused"]
              and any(p in (r.get("answer") or "") for p in GAP_PHRASES)]
    return {
        "refuse_rate": sum(1 for r in should if r["refused"]) / max(len(should), 1),
        "false_refuse_rate": sum(1 for r in normal if r["refused"]) / max(len(normal), 1),
        "gap_answer_rate": len(gap_ok) / max(len(gap), 1),
        "gap_refused": sum(1 for r in gap if r["refused"]),
        "gap_n": len(gap),
    }


def spec_stats(results: list[dict]) -> dict:
    """结构化题独立口径：指定参数行 + 所问字段 + 缺口说明，不走 doc Recall。"""
    specs = [r for r in results if r["type"] == "spec"]
    return {"spec_accuracy": sum(1 for r in specs if r.get("spec_ok")) / max(len(specs), 1),
            "spec_n": len(specs)}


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
