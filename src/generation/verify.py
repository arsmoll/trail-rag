"""引用校验：把每个带 [n] 角标的句子，拿去和被引用的父块做蕴含打分。

为什么是"独立校验"：模型自己说"依据 [1]"没有任何约束力，必须由外部对
(句子, 资料) 重新打分，这一步与生成完全分离，才谈得上可审计。

三个判定口径（都是踩了坑之后定的）：
1. 子块 + 父块都打分取高分。结论型句子常常只写在父块里，只看子块会把真话误判成编造。
2. 缺口陈述（"资料里没有记录X"）豁免，它不解锁任何事实，不该算成编造。
3. 按句聚合。一句挂多条资料时，只要有一条能撑住就算这句有出处；
   撑不住的那几条记为 redundant（冗余角标），单独统计，但不判 fail。
   真正的失败是"整句没有任何一条资料撑得住"。
"""

from __future__ import annotations

import re

from src.config import Cfg, cfg as default_cfg
from src.models import Citation, CitationReport, Hit

MARK_RE = re.compile(r"\[(\d+)\]")
# 一句 = 到句末标点为止 + 紧跟其后的全部 [n] 角标。
# 用 findall 而不是 split，就是为了让角标归属它真正支撑的那句话。
SENT_WITH_MARK = re.compile(r"[^\n。！？!?]*[。！？!?](?:\[\d+\])*|[^\n。！？!?]+")
# 缺口陈述：只声明"资料里没有"，不引入新事实，因此不需要角标，也不计入失败率。
GAP_RE = re.compile(
    r"(资料[里中]?没有记录|资料未记录|未记录|没有记录|未测量|没有测量|未提供|无法确认|未携带|未标注)"
)


def split_sentences_with_marks(answer: str) -> list[str]:
    out = []
    for m in SENT_WITH_MARK.finditer(answer):
        s = m.group().strip()
        if s:
            out.append(s)
    return out


def split_claims(answer: str) -> list[str]:
    return [s for s in split_sentences_with_marks(answer) if MARK_RE.search(s)]


def cited_indices(claim: str, n_hits: int) -> list[int]:
    ids = [int(m) for m in MARK_RE.findall(claim)]
    return [i for i in ids if 1 <= i <= n_hits]


def grade(score: float, cfg: Cfg) -> str:
    if score >= cfg.citation_pass:
        return "pass"
    if score >= cfg.citation_weak:
        return "weak"
    return "fail"


def verify(answer: str, hits: list[Hit], reranker, cfg: Cfg | None = None) -> CitationReport:
    cfg = cfg or default_cfg
    report = CitationReport()

    refs: list[tuple[int, Hit, str, str]] = []  # (n, hit, 句子, 子块文本)
    for sent in split_sentences_with_marks(answer):
        clean = MARK_RE.sub("", sent).strip()
        idxs = cited_indices(sent, len(hits))
        if not idxs:
            # 缺口陈述豁免；其余无角标陈述句视为无出处，直接判 fail，不参与打分
            report.citations.append(Citation(
                n=0, chunk_id=0, claim=clean, score=0.0,
                verdict="exempt" if GAP_RE.search(clean) else "fail"))
            continue
        for n in idxs:
            h = hits[n - 1]
            child = (h.meta or {}).get("embed_text") or h.text
            refs.append((n, h, clean, child))

    # 两级打分：先只比子块（便宜），子块分不够再看父块。
    # 结论型句子常常只写在父块里（实测同一句 0.391 vs 0.914），但父块更长、更慢，
    # 所以不无条件对每个引用跑两遍。
    # 去重：同一 (句子, 资料) 组合只打一次分（重复角标、多句引同一块都会撞上）。
    keys = list({(claim, child) for _, _, claim, child in refs})
    child_map = dict(zip(keys, reranker.predict(keys))) if keys else {}
    scores_child = [float(child_map[(claim, child)]) for _, _, claim, child in refs]

    need_parent = [i for i, s in enumerate(scores_child) if s < cfg.citation_weak]
    scores: list[float] = list(scores_child)
    if need_parent:
        pkeys = list({(refs[i][2], refs[i][1].parent_text) for i in need_parent})
        parent_map = dict(zip(pkeys, reranker.predict(pkeys)))
        for i in need_parent:
            s = float(parent_map[(refs[i][2], refs[i][1].parent_text)])
            if s > scores[i]:
                scores[i] = s

    by_claim: dict[str, list[tuple[int, float, int]]] = {}
    for (n, h, clean, _), s in zip(refs, scores):
        by_claim.setdefault(clean, []).append((n, s, h.chunk_id))

    for clean, claim_refs in by_claim.items():
        top = max(s for _, s, _ in claim_refs)
        top_verdict = grade(top, cfg)
        for n, s, cid in claim_refs:
            if grade(s, cfg) == "fail" and top_verdict != "fail":
                verdict = "redundant"  # 这条资料并不支撑该句
            elif top_verdict == "fail":
                verdict = "fail"
            else:
                verdict = grade(s, cfg)
            report.citations.append(Citation(n=n, chunk_id=cid, claim=clean,
                                             verdict=verdict, score=round(s, 4)))
    return report


def bad_claims(report: CitationReport) -> list[str]:
    """返回需要重写的问题句（去重，避免同一句反馈两遍）。"""
    seen = []
    for c in report.citations:
        if c.verdict == "fail" and c.claim not in seen:
            seen.append(c.claim)
    return seen


def cited_doc_ids(report: CitationReport, hits: list[Hit]) -> set[str]:
    return {hits[c.n - 1].doc_id for c in report.citations
            if 1 <= c.n <= len(hits) and c.verdict in ("pass", "weak")}
