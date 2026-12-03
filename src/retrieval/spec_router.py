"""参数类问题的路由：先查参数表，命中就直接给带出处的事实，不经过 LLM。

三个不变的原则：
1. 参数表只回答"表里确实有的数字"，不替用户做"够不够用"的判断——那需要路线气候实测，仍走 RAG。
2. 查不到就返回 None，交回主链（主链的闸门再决定拒答），绝不编一个型号。
3. 答案文本由数据行直接拼出，带 source_url，因此这条路径天然满足"答案必须有出处"。
"""

from __future__ import annotations

from src.retrieval.spec_query import SpecQuery, format_rows, parse_question, query_specs

# 只有出现参数字段或型号才认为是参数问题。
# 像"格聂八月睡袋够不够"没有数值条件、也没提型号，不该被路由进来。
def is_spec_question(q: SpecQuery) -> bool:
    return bool(q.conditions) or q.model is not None


def answer_from_specs(question: str) -> str | None:
    """命中参数表则返回带出处的事实文本；未命中或不是参数问题则返回 None。"""
    q = parse_question(question)
    if not is_spec_question(q):
        return None
    rows = query_specs(q)
    if not rows:
        return None
    return "参数表查询结果（均为官方标称，未标测试标准的以商品页为准）：\n" + format_rows(rows)


if __name__ == "__main__":
    import sys

    q = " ".join(sys.argv[1:]) or "安踏欧文一多重"
    print(answer_from_specs(q) or "未命中参数表，交回主链")
