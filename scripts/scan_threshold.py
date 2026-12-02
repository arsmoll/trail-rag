"""拒答阈值离线扫描（05 文档第 6 节的"阈值扫描"）。

输入：run_eval 产出的 results JSON（必须含 hit_scores 字段）。
做法：不改代码重跑，直接用保存下来的向量分/重排分重新判定"该不该拒"，
     再和 must_refuse 标签对上算指标 —— 这样一次跑批可以扫很多组阈值。

    python -m scripts.scan_threshold --in results/C4_scored.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def decide(hits: list[dict], rule: dict) -> bool:
    top_vec = hits[0]["vec"] if hits else 0.0
    top_rr = max((h["rerank"] for h in hits), default=0.0)
    if not hits:
        return True
    if rule["kind"] == "or":
        return top_vec < rule["vec"] or top_rr < rule["rerank"]
    if rule["kind"] == "and":
        return top_vec < rule["vec"] and top_rr < rule["rerank"]
    # coverage：单篇分数不够时，看有多少篇达到"弱相关"线
    if top_rr >= rule["rerank"]:
        return False
    n_weak = sum(1 for h in hits if h["rerank"] >= rule["lo"])
    return n_weak < rule["k"]


def score_rule(cases: list[dict], rule: dict) -> dict:
    should = [c for c in cases if c["must_refuse"]]
    normal = [c for c in cases if not c["must_refuse"]]
    ref = sum(1 for c in should if decide(c["hit_scores"], rule))
    fal = sum(1 for c in normal if decide(c["hit_scores"], rule))
    return {
        "refuse_rate": round(ref / max(len(should), 1), 4),
        "false_refuse_rate": round(fal / max(len(normal), 1), 4),
        "balanced": round((ref / max(len(should), 1) + (1 - fal / max(len(normal), 1))) / 2, 4),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", default="results/C4_scored.json")
    ap.add_argument("--out", default="results/threshold_scan.json")
    a = ap.parse_args()
    data = json.loads(Path(a.inp).read_text(encoding="utf-8"))
    cases = data["results"]

    rows = []
    for vr in (0.30, 0.35, 0.40):
        for rr in (0.10, 0.15, 0.20, 0.25, 0.30):
            rows.append({"rule": f"or v<{vr} r<{rr}", **score_rule(cases, {"kind": "or", "vec": vr, "rerank": rr})})
    for vr in (0.30, 0.35):
        for rr in (0.05, 0.10, 0.15):
            rows.append({"rule": f"and v<{vr} r<{rr}", **score_rule(cases, {"kind": "and", "vec": vr, "rerank": rr})})
    for rr in (0.15, 0.20, 0.25, 0.30):
        for lo in (0.08, 0.12, 0.16):
            for k in (2, 3):
                rows.append({"rule": f"cov r<{rr} lo{lo} k{k}",
                             **score_rule(cases, {"kind": "cov", "rerank": rr, "lo": lo, "k": k})})

    rows.sort(key=lambda x: (-x["balanced"], x["false_refuse_rate"]))
    for r in rows[:12]:
        print(f"{r['rule']:22s} refuse={r['refuse_rate']:.3f} false={r['false_refuse_rate']:.3f} bal={r['balanced']:.3f}")

    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n全部 {len(rows)} 组已写入 {a.out}")


if __name__ == "__main__":
    main()
