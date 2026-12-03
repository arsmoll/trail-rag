"""问答主链：闸门 → 检索 → 生成 → 独立校验 → 重生成 → 降级 → 追踪落库。

用法：
    python -m src.generation.pipeline "格聂八月带舒适温标5℃的睡袋够不够"
"""

from __future__ import annotations

import json
import sys
import time

import psycopg

from src.config import Cfg, cfg as default_cfg
from src.generation import prompt, verify
from src.generation.llm import OpenAICompatLLM
from src.models import Answer
from src.retrieval.search import Retriever, guard
from src.retrieval.spec_router import answer_from_specs
from src.retrieval.rewrite import dual_search, rewrite_query


def _write_trace(conn, query: str, hits, ans: Answer, report, latency: dict, reason: str = "") -> int:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO traces (query, hits, answer, citations, refused, refuse_reason, degraded, latency_ms)"
            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (query,
             json.dumps([{"doc_id": h.doc_id, "chunk_id": h.chunk_id,
                          "vec": round(h.vec_score, 4), "bm25": round(h.bm25_score, 3),
                          "rrf": round(h.rrf_score, 4), "rerank": round(h.rerank_score, 4)}
                         for h in hits], ensure_ascii=False),
             ans.answer,
             json.dumps([{"n": c.n, "verdict": c.verdict, "score": c.score,
                          "claim": c.claim[:80]} for c in report.citations], ensure_ascii=False),
             ans.refuse, ans.refuse_reason, ans.degraded, json.dumps(latency)),
        )
        return cur.fetchone()[0]


def answer_question(question: str, flt: dict | None = None, cfg: Cfg | None = None,
                    llm=None, retriever: Retriever | None = None,
                    trace: bool = True, hits=None, history: list | None = None) -> Answer:
    """hits 可外部传入（评测里复用同一次检索，避免把 rerank 跑两遍）。"""
    cfg = cfg or default_cfg
    t0 = time.time()
    rewritten = question
    if history and cfg.use_query_rewrite:
        llm = llm or OpenAICompatLLM(cfg)
        rewritten = rewrite_query(question, history, llm)
    effective_question = rewritten

    # 参数类问题先走结构化路由：查得到就直接用带出处的事实作答，
    # 省掉检索、生成、校验三段；查不到返回 None，继续走主链由闸门决定拒答。
    if cfg.use_spec_router:
        try:
            spec_text = answer_from_specs(effective_question)
        except Exception:  # 表不存在/数据库不可用时不能让整条问答挂掉
            spec_text = None
        if spec_text:
            ans = Answer(answer=spec_text, evidence=[{"source": "gear_specs"}],
                         confidence="high",
                         uncertainty=(f"已将多轮问题改写为：{rewritten}" if rewritten != question else ""))
            if trace:
                _append_trace(question, [], ans, [], {"total": int((time.time() - t0) * 1000)},
                              "结构化路由命中参数表")
            return ans

    retriever = retriever or Retriever(cfg)
    if hits is None:
        hits, top = dual_search(question, rewritten, retriever, flt, cfg)
    else:
        top = max((h.vec_score for h in hits), default=0.0)

    refuse, why = guard(hits, top, cfg)
    if refuse:
        ans = Answer(answer=prompt.REFUSE_ANSWER, refuse=True, refuse_reason=why, confidence="low")
        ans.evidence = []
        ans.uncertainty = "提问超出语料覆盖范围或检索不到可靠依据。"
        if rewritten != question:
            ans.uncertainty += f" 已尝试改写为：{rewritten}，并保留原问双路检索。"
        if trace:
            _append_trace(question, hits, ans, [], {"total": int((time.time() - t0) * 1000)}, why)
        return ans

    llm = llm or OpenAICompatLLM(cfg)
    raw = llm.chat(prompt.build_messages(effective_question, hits))
    ans = Answer(answer=raw, evidence=[{"doc_id": h.doc_id, "chunk_id": h.chunk_id} for h in hits[:3]])
    report = verify.verify(raw, hits, retriever.reranker, cfg) if cfg.use_verify else None

    if report and report.fail_ratio > cfg.citation_fail_ratio:
        bad = verify.bad_claims(report)
        raw2 = llm.chat(prompt.build_messages(effective_question, hits, bad))
        ans = Answer(answer=raw2, evidence=ans.evidence, uncertainty="已按校验反馈重写过一次。")
        report = verify.verify(raw2, hits, retriever.reranker, cfg)

    if report and report.fail_ratio > cfg.guard_fail_ratio:
        degraded = prompt.degrade_answer(hits, report)
        degraded.evidence = ans.evidence
        degraded.citations = report.citations
        if trace:
            _append_trace(question, hits, degraded, report.citations,
                          {"total": int((time.time() - t0) * 1000)}, "校验失败率过高，已降级")
        return degraded

    if report:
        ans.citations = report.citations
        ans.confidence = "high" if (report.failed == 0 and report.weak == 0) else "medium"
    if rewritten != question:
        note = f"已将多轮问题改写为：{rewritten}；原问与改写问双路检索。"
        ans.uncertainty = (ans.uncertainty + " " + note).strip() if ans.uncertainty else note
    if trace:
        _append_trace(question, hits, ans, report.citations if report else [],
                      {"total": int((time.time() - t0) * 1000)})
    return ans


def _append_trace(question, hits, ans, citations, latency, reason="") -> None:
    """追踪落库失败不应影响回答本身。"""
    try:
        with psycopg.connect(default_cfg.pg_dsn) as conn:
            ans.trace_id = _write_trace(conn, question, hits, ans, type("R", (), {"citations": citations})(), latency, reason)
    except Exception as e:  # noqa: BLE001
        print(f"[warn] trace 写入失败：{e}", file=sys.stderr)


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or "格聂八月带舒适温标5℃的睡袋够不够"
    a = answer_question(q)
    print("拒答:", a.refuse, a.refuse_reason)
    print("降级:", a.degraded, "| 置信:", a.confidence)
    print(a.answer)
