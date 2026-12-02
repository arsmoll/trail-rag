"""重排器微基准：同一批真实 (query, embed_text) 上比较 线程数 / max_length / 截断。

每配一个就打印并落盘一行，长跑中断也不丢结果。
用法：python scripts/bench_rerank.py
写 results/bench_rerank.json（每次覆盖完整结果）。
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import torch  # noqa: E402

from src.config import cfg  # noqa: E402
from src.retrieval.search import Retriever  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
QS = ["格聂牧场八月的夜里大概多少度？", "穿篮球鞋去格聂走碎石垭口行不行？",
      "同一个睡袋，为什么在武功山够用、在格聂不够？", "三条线夜里的体感温度差多少？"]


def build_batches(retriever: Retriever) -> list[list[tuple[str, str]]]:
    out = []
    for q in QS:
        vec = retriever.vec_search(q)
        rows = retriever._fetch_chunks([c for c, _ in vec])
        pairs = [(q, rows[c]["meta"].get("embed_text") or rows[c]["content"])
                 for c, _ in vec[: cfg.rerank_pool] if c in rows]
        out.append(pairs)
    return out


def main():
    retriever = Retriever(cfg)
    from sentence_transformers import CrossEncoder

    model_path = str(cfg.data_dir / "models" / cfg.rerank_model.split("/")[-1])
    batches = build_batches(retriever)
    print("候选对字符数：", [[len(t) for _, t in b] for b in batches])

    model = CrossEncoder(model_path, device="cpu", max_length=512)
    results, ref = [], None

    def run(label, max_length, trunc=None, threads=4, batch=12):
        nonlocal ref
        torch.set_num_threads(threads)
        model.max_length = max_length
        scores, times = [], []
        for pairs in batches:
            p = [(q, t[:trunc] if trunc else t) for q, t in pairs]
            best = 1e9
            for _ in range(2):  # 取两次的最小值，压掉系统抖动
                s = time.perf_counter()
                sc = [float(v) for v in model.predict(p, batch_size=batch, show_progress_bar=False)]
                best = min(best, (time.perf_counter() - s) * 1000)
            times.append(best)
            scores.append([round(v, 3) for v in sc])
        if ref is None:
            ref, drift, flip = scores, 0.0, 0
        else:
            d, flip = [], 0
            for a, b in zip(ref, scores):
                d += [abs(x - y) for x, y in zip(a, b)]
                flip += (a.index(max(a)) != b.index(max(b)))
            drift = round(sum(d) / len(d), 4)
        row = {"label": label, "max_length": max_length, "trunc": trunc, "threads": threads,
               "mean_ms": round(statistics.mean(times), 1), "each_ms": [round(t, 1) for t in times],
               "drift": drift, "top1_flip": flip}
        results.append(row)
        print(f"{label:22s} {row['mean_ms']:7.1f}ms  drift={drift}  top1_flip={flip}", flush=True)
        (ROOT / "results" / "bench_rerank.json").write_text(
            json.dumps({"n_pairs": cfg.rerank_pool, "results": results}, ensure_ascii=False, indent=1), encoding="utf-8")

    run("base t4 len512", 512)
    for t in (6, 8):
        run(f"t{t} len512", 512, threads=t)
    for ml in (256, 192, 128):
        run(f"t4 len{ml}", ml)
    run("t4 len256 trunc300", 256, trunc=300)
    run("t4 len192 trunc300", 192, trunc=300)


if __name__ == "__main__":
    main()
