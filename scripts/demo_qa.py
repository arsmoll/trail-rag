"""Step 6 验收脚本：跑一组真实问题，打印回答、引用判定与拒答理由。

    python -m scripts.demo_qa
结果同时写入 data/processed/step6_demo.log，供面试/答辩时出示。
"""

from __future__ import annotations

import sys
from pathlib import Path

from src.generation import verify as V
from src.generation.llm import OpenAICompatLLM
from src.generation.pipeline import answer_question
from src.retrieval.search import Retriever
from src.config import cfg

QUESTIONS = [
    "格聂八月带舒适温标5℃的睡袋够不够",
    "格聂牧场晚上大概多少度",
    "武功山十二月冷不冷，要带什么",
    "南太行下雨天走天梯什么体验",
    "武功山坐索道多少钱",          # 数据缺口 → 应拒答
    "四姑娘山二峰冬天需要什么装备",  # 域外 → 应拒答
]


def main() -> None:
    out = Path("data/processed/step6_demo.log")
    out.parent.mkdir(parents=True, exist_ok=True)
    retriever = Retriever(cfg)
    llm = OpenAICompatLLM(cfg)
    lines: list[str] = []

    for q in QUESTIONS:
        a = answer_question(q, llm=llm, retriever=retriever, trace=False)
        lines.append(f"\n{'='*70}\nQ: {q}")
        lines.append(f"拒答={a.refuse} reason={a.refuse_reason or '-'} 降级={a.degraded} 置信={a.confidence}")
        lines.append(a.answer.strip())
        if not a.refuse:
            hits, _ = retriever.search(q, None, cfg)
            rep = V.verify(a.answer, hits, retriever.reranker, cfg)
            for c in rep.citations:
                lines.append(f"  [{c.n}] {c.verdict:4s} {c.score:.3f}  {c.claim[:50]}")
            lines.append(f"  fail_ratio={rep.fail_ratio:.2f} pass={rep.passed} weak={rep.weak}")

    text = "\n".join(lines)
    print(text)
    out.write_text(text, encoding="utf-8")
    print(f"\n已写入 {out}")


if __name__ == "__main__":
    main()
