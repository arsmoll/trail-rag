"""Parent-Child 切分：子块负责检索，父块负责生成。

规则（与 04 文档 Step 3 一致，参数全部来自 config）：
- 父块 ~1000 token，子块 ~250 token，overlap 50
- 切分优先级：中文句号 → 换行 → 逗号，禁止在句中硬切（超长单句打 has_hard_cut）
- 表格：每行 + 复制表头 = 一个子块

用法：
    python -m src.index.chunker --report
"""

from __future__ import annotations

import json
import re
import statistics
from dataclasses import asdict
from pathlib import Path

from src.config import cfg
from src.models import Child, Parent

# 句末标点（切分优先用句号，其次分号/叹号/问号，最后才用逗号）
SENT_SPLIT_RE = re.compile(r"(?<=[。！？；!?;])\s*|\n+")
CLAUSE_SPLIT_RE = re.compile(r"(?<=[，,、])")

_ENCODER = None
TOKENIZER_FALLBACK = False


def count_tokens(text: str) -> int:
    """用 tiktoken 计数；不可用时退化为"1 个 token ≈ 1.5 个汉字"的估算。"""
    global _ENCODER, TOKENIZER_FALLBACK
    if _ENCODER is None:
        try:
            import tiktoken
            _ENCODER = tiktoken.get_encoding("cl100k_base")
        except Exception:  # noqa: BLE001 - 离线环境不应阻断切分
            _ENCODER = False
            TOKENIZER_FALLBACK = True
    if _ENCODER:
        return len(_ENCODER.encode(text))
    return max(1, int(len(text) / 1.5))


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in SENT_SPLIT_RE.split(text) if p and p.strip()]
    if len(parts) == 1 and count_tokens(text) > cfg.chunk_child_size:
        # 只有一句话却超长：退一步按逗号切
        parts = [p.strip() for p in CLAUSE_SPLIT_RE.split(text) if p and p.strip()]
    return parts


def _hard_cut(text: str, size: int) -> list[str]:
    """超长单句兜底：按 token 上限二分前缀，保证不吐半句以外的东西。"""
    out, rest = [], text
    while rest:
        if count_tokens(rest) <= size:
            out.append(rest)
            break
        low, high = 1, len(rest)
        while low < high:
            mid = (low + high + 1) // 2
            if count_tokens(rest[:mid]) <= size:
                low = mid
            else:
                high = mid - 1
        out.append(rest[:low])
        rest = rest[low:]
    return out


def _split_children(parent_text: str, child_size: int, overlap: int) -> list[str]:
    """按句子累积成子块，边界对齐句子，overlap 用尾部句群补齐。"""
    sents = split_sentences(parent_text)
    children: list[str] = []
    cur: list[str] = []
    cur_len = 0

    for sent in sents:
        n = count_tokens(sent)
        if n > child_size:
            if cur:
                children.append("".join(cur))
                cur, cur_len = [], 0
            children.extend(_hard_cut(sent, child_size))
            continue

        if cur and cur_len + n > child_size:
            children.append("".join(cur))
            tail, tail_len = [], 0
            for prev in reversed(cur):
                pn = count_tokens(prev)
                if tail_len + pn > overlap:
                    break
                tail.insert(0, prev)
                tail_len += pn
            cur, cur_len = tail, tail_len

        cur.append(sent)
        cur_len += n

    if cur:
        children.append("".join(cur))
    return [c.strip() for c in children if c.strip()]


def _is_table(content: str) -> bool:
    rows = [ln for ln in content.splitlines() if ln.strip()]
    return bool(rows) and sum(1 for ln in rows if ln.strip().startswith("|")) >= max(2, len(rows) // 2)


def _chunk_table(content: str) -> list[tuple[str, list[str]]]:
    """表格：父块是整张表，子块是"表头 + 单行"，保证一行能独立命中。"""
    rows = [ln.strip() for ln in content.splitlines() if ln.strip()]
    header = rows[0]
    body = [ln for ln in rows[2:] if ln.strip()] if len(rows) > 1 and set(rows[1].replace("|", "").strip()) <= {"-", ":", " "} else rows[1:]
    children = [f"{header}\n{row}" for row in body] or [content]
    return [(content, children)]


def chunk_section(section, parent_size: int, child_size: int, overlap: int) -> list[tuple[str, list[str]]]:
    """一个 Section → 若干 (父块文本, 子块列表)。"""
    if _is_table(section.content):
        return _chunk_table(section.content)

    sents = split_sentences(section.content)
    parents: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for sent in sents:
        n = count_tokens(sent)
        if n > parent_size:  # 超长单句先硬切再当父块
            if cur:
                parents.append("".join(cur))
                cur, cur_len = [], 0
            parents.extend(_hard_cut(sent, parent_size))
            continue
        if cur and cur_len + n > parent_size:
            parents.append("".join(cur))
            cur, cur_len = [], 0
        cur.append(sent)
        cur_len += n
    if cur:
        parents.append("".join(cur))

    result = []
    for p in parents:
        p = p.strip()
        if p:
            result.append((p, _split_children(p, child_size, overlap)))
    return result


def build(docs: list, parent_size: int | None = None, child_size: int | None = None,
          overlap: int | None = None) -> tuple[list[Parent], list[Child]]:
    parent_size = parent_size or cfg.chunk_parent_size
    child_size = child_size or cfg.chunk_child_size
    overlap = overlap if overlap is not None else cfg.chunk_overlap

    parents: list[Parent] = []
    children: list[Child] = []
    pid = cid = 0

    for doc in docs:
        for section in doc.sections:
            if not section.content.strip():
                continue
            if any(ex in section.heading for ex in cfg.index_exclude_sections):
                continue
            for ptext, ctexts in chunk_section(section, parent_size, child_size, overlap):
                meta = doc.meta.to_dict()
                meta["title"] = doc.title  # API 证据卡片与原文页需要标题
                pid += 1
                parents.append(Parent(local_id=pid, doc_id=doc.id, section_path=section.path,
                                      content=ptext, token_count=count_tokens(ptext), meta=meta))
                for ctext in ctexts:
                    cid += 1
                    head = section.path.split("/")[-1]
                    # 标题里常常只有起终点（如"龙山村到吊马庄两天行程"），没有路线名。
                    # 问题却会说"武功山和南太行"，只拼标题会让路线名完全没有进入向量表示，
                    # 实测 E051 因此一个 gold 都召不回。route/season 来自 frontmatter，属于元数据。
                    prefix = "｜".join(x for x in (doc.meta.route, doc.meta.season, doc.title, head) if x)
                    children.append(Child(
                        local_id=cid, parent_local_id=pid, doc_id=doc.id,
                        section_path=section.path, content=ctext,
                        token_count=count_tokens(ctext), meta=meta,
                        embed_text=f"{prefix}\n{ctext}"))
    return parents, children


def report(parents: list[Parent], children: list[Child]) -> dict:
    sizes = sorted(c.token_count for c in children) or [0]
    n = len(sizes)
    p50 = statistics.median(sizes)
    p95 = sizes[min(n - 1, int(round(0.95 * (n - 1))))]
    hard = sum(1 for c in children if c.token_count > cfg.chunk_child_size * 1.15)
    return {
        "parents": len(parents),
        "children": len(children),
        "child_token_p50": int(p50),
        "child_token_p95": p95,
        "child_token_max": sizes[-1],
        "hard_cut_like": hard,
        "tokenizer_fallback": TOKENIZER_FALLBACK,
    }


def run() -> dict:
    docs_path = cfg.processed_dir / "documents.json"
    if not docs_path.exists():
        raise FileNotFoundError("先跑 python -m src.ingest.run 生成 documents.json")
    from src.models import Document, Meta, Section

    raw = json.loads(docs_path.read_text(encoding="utf-8"))
    docs = []
    for d in raw:
        docs.append(Document(
            id=d["id"], title=d["title"],
            sections=[Section(**s) for s in d["sections"]],
            meta=Meta(**d["meta"]),
        ))

    parents, children = build(docs)
    out = {"parents": [asdict(p) for p in parents], "children": [asdict(c) for c in children]}
    cfg.processed_dir.mkdir(parents=True, exist_ok=True)
    (cfg.processed_dir / "chunks.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return report(parents, children)


if __name__ == "__main__":
    s = run()
    print("，".join(f"{k}={v}" for k, v in s.items()))
