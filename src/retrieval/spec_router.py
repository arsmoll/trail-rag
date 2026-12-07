"""参数类问题的路由：先查参数表，命中就直接给带出处的事实，不经过 LLM。

三个不变的原则：
1. 参数表只回答"表里确实有的数字"，不替用户做"够不够用"的判断——那需要路线气候实测，仍走 RAG。
2. 查不到就返回 None，交回主链（主链的闸门再决定拒答），绝不编一个型号。
3. 答案文本由数据行直接拼出，带 source_url，因此这条路径天然满足"答案必须有出处"。
"""

from __future__ import annotations

import re

from src.retrieval.spec_query import (
    FIELDS,
    SpecQuery,
    format_rows,
    parse_question,
    query_specs,
    requested_fields,
)

# 判断类问题问的是"够不够/合不合适"，答案要靠路线气候实测，不是参数表能给的。
# 截图实测踩过：'格聂八月带舒适温标5℃的睡袋够不够' 被当成数值筛选，
# 列出五条 Sea to Summit 睡袋，用户完全没得到"够不够"的结论。
JUDGEMENT_RE = re.compile(
    r"够不够|够吗|够用|够不|合不合适|合适吗|行不行|行吗|能不能用|可不可以|"
    r"冷不冷|会不会冷|受不受得了|要不要带|需要带|建议|怎么选|哪个好|靠不靠谱"
)


def is_judgement(question: str) -> bool:
    return bool(JUDGEMENT_RE.search(question))


# 只有出现参数字段或型号才认为是参数问题。
# 像"格聂八月睡袋够不够"没有数值条件、也没提型号，不该被路由进来。
def is_spec_question(q: SpecQuery, question: str = "") -> bool:
    if is_judgement(question):
        return False
    return bool(q.conditions) or q.model is not None or bool(requested_fields(question) and q.category)


def answer_from_specs(question: str) -> str | None:
    """命中参数表则返回带出处的事实文本；未命中或不是参数问题则返回 None。"""
    q = parse_question(question)
    if not is_spec_question(q, question):
        return None
    rows = query_specs(q)
    if not rows:
        return None
    asked = requested_fields(question)
    if asked and not any(all(r.get(FIELDS[f][0]) is not None for f in asked) for r in rows):
        # 行存在但所问字段为空：明说缺口，不能把其他字段当答案，也不能泛化成"没有这款装备"。
        labels = {"weight_g": "整件重量", "fill_weight_g": "充绒量",
                  "waterproof_mm": "防水指数", "breathability_g": "透湿指数",
                  "comfort_temp_c": "舒适温标", "limit_temp_c": "极限温标",
                  "capacity_l": "容量", "r_value": "R 值", "fill_power": "蓬松度"}
        missing = "、".join(labels[f] for f in sorted(asked))
        return ("参数表有对应装备，但未记录" + missing + "，因此不能给出该数值。\n"
                "已记录的其他参数如下：\n" + format_rows(rows))
    return "参数表查询结果（均为官方标称，未标测试标准的以商品页为准）：\n" + format_rows(rows)


if __name__ == "__main__":
    import sys

    q = " ".join(sys.argv[1:]) or "安踏欧文一多重"
    print(answer_from_specs(q) or "未命中参数表，交回主链")
