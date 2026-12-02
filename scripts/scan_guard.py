"""拒答闸门网格扫描：用已跑完的评测结果（含 hit_scores）离线复算不同阈值。

不加载任何模型，只读 results/C4_scored.json（v2 带分数的输出），
对每组 (refuse_threshold, rerank_threshold) 重新判"拒/不拒"，
输出 refuse_rate（该拒的拒了多少）与 false_refuse_rate（不该拒的拒了多少）。

用法：python scripts/scan_guard.py
"""

import itertools
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "results" / "C4_scored.json"
OUT = ROOT / "results" / "guard_grid.json"


def decide(hits, vec_th, rr_th):
    """与 src.retrieval.search.guard 完全一致的判据：两道线取或。"""
    if not hits:
        return True
    top_vec = max(h["vec"] for h in hits)
    top_rr = max(h["rerank"] for h in hits)
    return top_vec < vec_th or top_rr < rr_th


def main():
    data = json.loads(SRC.read_text(encoding="utf-8"))
    rows = data["results"]
    should = [r for r in rows if r["must_refuse"]]
    normal = [r for r in rows if not r["must_refuse"]]

    grid = []
    for vec_th, rr_th in itertools.product([0.30, 0.35, 0.40, 0.45, 0.50], [0.02, 0.05, 0.08, 0.10, 0.15, 0.30]):
        refused_should = [r["id"] for r in should if decide(r["hit_scores"], vec_th, rr_th)]
        refused_normal = [r["id"] for r in normal if decide(r["hit_scores"], vec_th, rr_th)]
        grid.append({
            "vec_th": vec_th, "rr_th": rr_th,
            "refuse_rate": round(len(refused_should) / len(should), 4),
            "false_refuse_rate": round(len(refused_normal) / len(normal), 4),
            "north_star_gap": round((1 - len(refused_normal) / len(normal)) * len(refused_should) / len(should), 4),
            "false_refused_ids": refused_normal,
        })

    # 北极星口径（05 文档）：引用准确率 × (1 - 误拒率)。引用准确率由跑批给出，
    # 这里只算"闸门能影响的那部分"——所以叫 north_star_gap（= 1-误拒 × 该拒的拒到率）。
    grid.sort(key=lambda g: (-g["north_star_gap"], g["false_refuse_rate"]))
    OUT.write_text(json.dumps({"source": str(SRC), "grid": grid}, ensure_ascii=False, indent=1), encoding="utf-8")

    for g in grid[:6]:
        print(f"vec<{g['vec_th']} rr<{g['rr_th']}  refuse={g['refuse_rate']}  "
              f"false={g['false_refuse_rate']}  ns={g['north_star_gap']}  {g['false_refused_ids']}")


if __name__ == "__main__":
    main()
