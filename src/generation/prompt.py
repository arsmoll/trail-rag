"""生成层：Prompt 构造、LLM 调用、引用校验、降级。

核心约束（来自 04 文档 Step 6）：
- 只能用给定资料回答，资料没写就说没有
- 每个结论句后面必须带 [n] 角标，n 对应资料编号
- 输出结构与校验结构一致，否则无法自动核验
"""

from __future__ import annotations

from src.models import Answer, Citation, Hit

SYSTEM_PROMPT = """你是户外徒步资料助手。回答必须严格遵守：

1. 只能使用【资料】里出现的信息。资料没写的，直接说"资料里没有记录"，不要用常识补。
2. 每一个陈述句（包括开头那句结论）后面都必须标注引用编号，格式如 [1]；一句话用了两条资料就写 [1][2]。不带角标的句子会被判为编造。
3. 数字（温度、海拔、里程、价格）必须原样来自资料；资料写的是体感估计，你也要说明是"体感估计"。
4. 如果资料之间说法不一致，要指出不一致，不要择一而答。
5. 不要写"根据经验""一般来说"这类无出处的句子。
6. 资料确实缺少某项信息时，可以写一句"资料里没有记录X"，这句不需要角标。
7. 回答控制在 5 句以内，先给结论，再给依据。结论句要把判据写在同一个句子里（例如"舒适温标 5℃ 的睡袋在体感 0℃ 的那晚不够用[1]"），不要单独抛一句"结论：不够[1]"——孤零零一句论断最容易被判成无出处。"""

USER_TEMPLATE = """【资料】
{passages}

【问题】{question}

请按上面的规则作答。"""

FEEDBACK_TEMPLATE = """

【上一版回答的问题】
上一版回答中，以下句子找不到资料支撑，请重写：
{bad_claims}

重写要求：删掉没有资料支撑的内容，或改成资料里确实写了的表述。"""


def build_passages(hits: list[Hit]) -> str:
    parts = []
    for i, h in enumerate(hits, 1):
        meta = h.meta or {}
        head = f"[{i}] 来源：{h.doc_id}"
        if meta.get("route") and meta["route"] != "unknown":
            head += f"｜路线：{meta['route']}"
        if meta.get("season") and meta["season"] != "unknown":
            head += f"｜季节：{meta['season']}"
        if meta.get("evidence_type") == "personal_field":
            head += "｜本人实测"
        parts.append(f"{head}\n{h.parent_text.strip()}")
    return "\n\n".join(parts)


def build_messages(question: str, hits: list[Hit], bad_claims: list[str] | None = None) -> list[dict]:
    user = USER_TEMPLATE.format(passages=build_passages(hits), question=question)
    if bad_claims:
        user += FEEDBACK_TEMPLATE.format(bad_claims="\n".join(f"- {c}" for c in bad_claims))
    return [{"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user}]


REFUSE_ANSWER = ("资料里没有记录这个问题的相关信息。"
                 "本站语料只覆盖格聂牧场、武功山、南太行三条线，"
                 "且只在特定季节做过实测；问到这个范围之外，我不做推测。")


def degrade_answer(hits: list[Hit], report) -> Answer:
    """校验仍不过时降级：只给原文摘录，不给结论。"""
    quotes = []
    for i, h in enumerate(hits[:3], 1):
        quotes.append(f"[{i}] {h.parent_text.strip()[:200]}")
    return Answer(
        answer="自动校验未通过，下面只列与问题最接近的资料原文，不做结论：\n" + "\n".join(quotes),
        evidence=[{"doc_id": h.doc_id, "chunk_id": h.chunk_id} for h in hits[:3]],
        uncertainty="回答已降级为原文摘录，请自行判断。",
        degraded=True, confidence="low",
    )


def to_citation_report(pairs: list[tuple[Citation, str]]) -> list[Citation]:
    return [c for c, _ in pairs]
