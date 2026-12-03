"""校验成本 A/B：同一进程内交替开关 use_verify，量校验的真实增量。

跨档位的延迟不可比（机器内存状态会变），所以在同一个进程里对同一道题跑两遍，
只翻 use_verify 这一个开关，差值才是校验的成本。

用法：
    python scripts/bench_verify_cost.py            # 默认 5 题
    python scripts/bench_verify_cost.py --n 8
"""

from __future__ import annotations

import argparse
import json
import statistics as st
import time

from src.config import cfg as base_cfg
from src.generation.pipeline import answer_question

QUESTIONS = [
    "格聂牧场八月夜里大概多少度？",
    "穿篮球鞋去格聂走碎石垭口行不行？",
    "三条线里补给最稀疏的是哪条？",
    "南太行那趟冲锋衣被雨打透了吗？",
    "同一个睡袋，为什么在武功山够用、在格聂不够？",
    "南太行的雾和风是全天持续还是阵发？",
    "武功山十二月夜里冷不冷，大概几度？",
    "三条线的雨在时间上有什么共同规律？",
]


def run(question: str, use_verify: bool) -> tuple[float, int]:
    cfg = base_cfg.model_copy(update={"use_verify": use_verify})
    t0 = time.perf_counter()
    ans = answer_question(question, cfg=cfg)
    dt = (time.perf_counter() - t0) * 1000
    return dt, len(getattr(ans, "citations", []) or [])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=5)
    args = ap.parse_args()

    print("[warmup] 预热中…")
    run(QUESTIONS[0], True)

    rows = []
    for q in QUESTIONS[: args.n]:
        off, _ = run(q, False)
        on, n_cites = run(q, True)
        rows.append({"q": q, "off_ms": round(off), "on_ms": round(on),
                     "delta_ms": round(on - off), "citations": n_cites})
        print(f"  关 {off/1000:5.1f}s → 开 {on/1000:5.1f}s "
              f"（{'+' if on >= off else ''}{(on-off)/1000:.1f}s，{n_cites} 条角标）{q}")

    deltas = [r["delta_ms"] for r in rows]
    out = {
        "n": len(rows),
        "median_delta_ms": round(st.median(deltas)),
        "mean_delta_ms": round(sum(deltas) / len(deltas)),
        "rows": rows,
    }
    print(f"\n校验增量：中位 +{out['median_delta_ms']/1000:.1f}s，"
          f"均值 +{out['mean_delta_ms']/1000:.1f}s（n={out['n']}）")
    with open("results/bench_verify_cost.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("已写入 results/bench_verify_cost.json")


if __name__ == "__main__":
    main()
