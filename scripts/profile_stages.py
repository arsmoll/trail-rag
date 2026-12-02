"""分阶段耗时剖析：把一次问答拆成 检索 / 生成 / 校验 / 重写 / 落库，逐段计时。

用法：
    python scripts/profile_stages.py            # 默认 8 题
    python scripts/profile_stages.py 12         # 指定题数

只读评测集里的真实问题，不写库（trace=False），结果写 results/profile_stages.json。
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import cfg  # noqa: E402
from src.generation import prompt, verify  # noqa: E402
from src.generation.llm import OpenAICompatLLM  # noqa: E402
from src.models import Answer  # noqa: E402
from src.retrieval.search import Retriever, guard  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def pick(n: int) -> list[str]:
    """按题型等距抽样，避免只测最好答的 fact 题。"""
    rows = [json.loads(l) for l in (ROOT / "data/eval/eval_set_v0.1.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    by = {}
    for r in rows:
        if r["must_refuse"]:
            continue
        by.setdefault(r["type"], []).append(r["question"])
    out = []
    for t, qs in by.items():
        step = max(1, len(qs) // max(1, n // len(by)))
        out += qs[::step][: max(1, n // len(by))]
    return out[:n]


def run_one(q: str, retriever: Retriever, llm: OpenAICompatLLM) -> dict:
    t = {}
    s = time.time()
    hits, top = retriever.search(q, None, cfg)
    t["retrieval_ms"] = int((time.time() - s) * 1000)

    refuse, _ = guard(hits, top, cfg)
    if refuse:
        t["total_ms"] = t["retrieval_ms"]
        return {"q": q, "refused": True, "stages": t}

    s = time.time()
    raw = llm.chat(prompt.build_messages(q, hits))
    t["llm_gen_ms"] = int((time.time() - s) * 1000)
    t["gen_completion_tokens"] = (llm.last_usage or {}).get("completion_tokens", 0)
    t["gen_prompt_tokens"] = (llm.last_usage or {}).get("prompt_tokens", 0)

    s = time.time()
    report = verify.verify(raw, hits, retriever.reranker, cfg)
    t["verify_ms"] = int((time.time() - s) * 1000)

    t["rewrite"] = False
    if report.fail_ratio > cfg.citation_fail_ratio:
        t["rewrite"] = True
        s = time.time()
        raw2 = llm.chat(prompt.build_messages(q, hits, verify.bad_claims(report)))
        t["llm_rewrite_ms"] = int((time.time() - s) * 1000)
        s = time.time()
        verify.verify(raw2, hits, retriever.reranker, cfg)
        t["verify_rewrite_ms"] = int((time.time() - s) * 1000)

    t["total_ms"] = int((time.time() - s) * 0 + sum(v for k, v in t.items() if k.endswith("_ms")))
    return {"q": q, "refused": False, "stages": t, "answer_chars": len(raw)}


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    retriever = Retriever(cfg)
    llm = OpenAICompatLLM(cfg)
    rows = []
    for i, q in enumerate(pick(n), 1):
        r = run_one(q, retriever, llm)
        rows.append(r)
        st = r["stages"]
        print(f"[{i:2d}/{n}] total={st['total_ms']:6d}ms  "
              f"retr={st['retrieval_ms']:5d}  gen={st.get('llm_gen_ms', 0):5d}  "
              f"verify={st['verify_ms']:5d}  rewrite={st.get('llm_rewrite_ms', 0):5d}  {q[:28]}")

    ok = [r for r in rows if not r["refused"]]
    keys = ["retrieval_ms", "llm_gen_ms", "verify_ms", "llm_rewrite_ms", "verify_rewrite_ms", "total_ms"]
    agg = {k: {"mean": round(statistics.mean([r["stages"].get(k, 0) for r in ok]), 1),
               "max": max(r["stages"].get(k, 0) for r in ok)} for k in keys}
    agg["n"] = len(ok)
    agg["rewrite_count"] = sum(1 for r in ok if r["stages"].get("rewrite"))
    tot = agg["total_ms"]["mean"]
    print("\n占比：", {k: f"{agg[k]['mean'] / tot:.0%}" for k in keys[:-1]}, f"（均值 {tot:.0f}ms）")
    (ROOT / "results" / "profile_stages.json").write_text(
        json.dumps({"summary": agg, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
