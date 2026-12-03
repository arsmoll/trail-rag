"""多轮查询改写：最近 3 轮 → 独立问题；改写 + 原问双路检索。

改写失败、为空、超长都回退原问。双路结果按 chunk_id 去重，避免模型改错时
把原本能命中的证据也弄丢。
"""
from __future__ import annotations

from src.models import Hit

PROMPT = """把用户最新问题改写成独立完整的问题，只输出改写结果，不要解释。
必须保留原问题中的路线、季节、装备、数值与否定含义；不知道就原样返回。
只补理解最新问题必需的实体，不要把历史答案里的起终点、天数、温度整段搬进新问题。
"这个/那个/呢/怎么样"要补上历史中的路线与对象，以及该对象的属性（如通过性、表现、是否够用）。
省略的谓语也要补齐，例如"几点下"在历史谈雨时应写成"几点下雨"。
若最新问题本身已完整，原样返回；但语法完整、实体仍依赖历史的（如"队友失温怎么处理"）必须补路线。
示例：历史在谈武功山龙山村到吊马庄两天路线，最新问"补给方便吗" → 武功山补给方便吗（不要带起终点和天数）
示例：历史在谈格聂高反，最新问"队友失温怎么处理" → 格聂队友失温怎么处理
示例：历史在谈南太行马武寨到韩口路线，最新问"天梯呢" → 南太行天梯段通过性如何
示例：历史在谈格聂篮球鞋，最新问"冲锋衣怎么样" → 格聂冲锋衣表现如何
对话历史：
{history}
最新问题：{query}"""


def _history_text(history: list) -> str:
    lines = []
    for item in history[-3:]:
        if isinstance(item, dict) and "role" in item:
            lines.append(f"{item.get('role', 'user')}: {item.get('content', '')}")
        elif isinstance(item, dict):
            lines.append(f"用户: {item.get('question', '')}\n助手: {item.get('answer', '')}")
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            lines.append(f"用户: {item[0]}\n助手: {item[1]}")
    return "\n".join(lines)


def rewrite_query(query: str, history: list | None, llm) -> str:
    """返回可独立检索的问题；任何异常都安全回退到原问。"""
    if not history:
        return query
    text = _history_text(history)
    if not text.strip():
        return query
    try:
        rewritten = llm.chat([{"role": "user", "content": PROMPT.format(history=text, query=query)}])
    except Exception:
        return query
    rewritten = (rewritten or "").strip().strip('"\'` ')
    for prefix in ("改写结果：", "改写结果:", "独立问题：", "独立问题:"):
        if rewritten.startswith(prefix):
            rewritten = rewritten[len(prefix):].strip()
    rewritten = rewritten.strip('"\'` ')
    # 多行解释不是合法输出；超过 50 字也按失败处理（04 Step 8 契约）。
    if not rewritten or len(rewritten) > 50 or "\n" in rewritten:
        return query
    return rewritten


def merge_hits(original: list[Hit], rewritten: list[Hit], top_n: int) -> list[Hit]:
    """按 chunk_id 去重，优先保留重排分高的版本；未开重排时保 RRF 高者。"""
    merged: dict[int, Hit] = {}
    for hit in list(original) + list(rewritten):
        old = merged.get(hit.chunk_id)
        if old is None or (hit.rerank_score, hit.rrf_score) > (old.rerank_score, old.rrf_score):
            merged[hit.chunk_id] = hit
    return sorted(merged.values(),
                  key=lambda h: (h.rerank_score, h.rrf_score, h.vec_score),
                  reverse=True)[:top_n]


def dual_search(query: str, rewritten: str, retriever, flt, cfg) -> tuple[list[Hit], float]:
    if rewritten == query:
        return retriever.search(query, flt, cfg)
    original_hits, original_top = retriever.search(query, flt, cfg)
    rewritten_hits, rewritten_top = retriever.search(rewritten, flt, cfg)
    return merge_hits(original_hits, rewritten_hits, cfg.rerank_top_n), max(original_top, rewritten_top)
