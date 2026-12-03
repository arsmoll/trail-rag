"""全局数据结构：全项目只认这一份定义，各模块不许自己造结构。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Meta:
    """语料元数据，与 frontmatter 字段一一对应。"""

    route: str = "unknown"
    season: str = "unknown"
    altitude: str = "unknown"
    category: str = "unknown"
    source_url: str = ""
    collected_at: str = ""
    author_note: str = ""
    evidence_type: str = "unknown"
    sample_size: int = 0
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "route": self.route,
            "season": self.season,
            "altitude": self.altitude,
            "category": self.category,
            "source_url": self.source_url,
            "collected_at": self.collected_at,
            "author_note": self.author_note,
            "evidence_type": self.evidence_type,
            "sample_size": self.sample_size,
            "tags": list(self.tags),
        }


@dataclass
class Section:
    level: int              # 1 = '#', 2 = '##' ...
    heading: str
    content: str
    path: str               # "格聂牧场/气候概况"


@dataclass
class Document:
    id: str                 # 文件名去扩展名，即 doc_id
    title: str
    sections: list[Section] = field(default_factory=list)
    meta: Meta = field(default_factory=Meta)


@dataclass
class Parent:
    """喂给模型的完整上下文块。"""

    local_id: int
    doc_id: str
    section_path: str
    content: str
    token_count: int
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Child:
    """检索的最小单元。"""

    local_id: int
    parent_local_id: int
    doc_id: str
    section_path: str
    content: str
    token_count: int
    meta: dict[str, Any] = field(default_factory=dict)
    # 用于检索的文本：标题 + 章节名 + 正文。
    # 实测"夜里大概多少度"这类问题，无标题上下文的片段重排分 0.179，
    # 加上"格聂牧场8月夜间温度实测"后升到 0.999——片段必须自带出处语境。
    embed_text: str = ""


@dataclass
class Hit:
    """一条检索结果。四路分数必须全部保留，归因与消融全靠它们。"""

    chunk_id: int
    parent_id: int
    doc_id: str
    text: str
    parent_text: str
    vec_score: float = 0.0
    bm25_score: float = 0.0
    rrf_score: float = 0.0
    rerank_score: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Citation:
    n: int
    chunk_id: int
    claim: str = ""
    verdict: str = "unverified"   # pass | weak | fail | unverified
    score: float = 0.0


@dataclass
class CitationReport:
    citations: list[Citation] = field(default_factory=list)

    @property
    def fail_ratio(self) -> float:
        # 分母排除 exempt（缺口陈述）与 redundant（多余角标）：
        # 它们都不是"编造"，不能拿来拉低通过率。
        judged = [c for c in self.citations if c.verdict in ("pass", "weak", "fail")]
        if not judged:
            return 0.0
        failed = sum(1 for c in judged if c.verdict == "fail")
        return failed / len(judged)

    @property
    def failed(self) -> int:
        return sum(1 for c in self.citations if c.verdict == "fail")

    @property
    def redundant(self) -> int:
        return sum(1 for c in self.citations if c.verdict == "redundant")

    @property
    def exempt(self) -> int:
        return sum(1 for c in self.citations if c.verdict == "exempt")

    @property
    def passed(self) -> int:
        return sum(1 for c in self.citations if c.verdict == "pass")

    @property
    def weak(self) -> int:
        return sum(1 for c in self.citations if c.verdict == "weak")


@dataclass
class Answer:
    answer: str
    evidence: list[dict[str, Any]] = field(default_factory=list)
    uncertainty: str = ""
    refuse: bool = False
    refuse_reason: str = ""
    degraded: bool = False
    confidence: str = "unknown"   # high | medium | low | unknown
    # 校验结果随答案一起返回，评测/API 就不必再跑第二遍重排
    citations: list[Citation] = field(default_factory=list)
    trace_id: int | None = None
