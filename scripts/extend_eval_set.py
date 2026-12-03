"""把已人工核对的 24 条 spec 与 18 条多轮口语题追加到 86 题基集。

gold_specs 由公开 CSV 行计算，而非由系统答案反推；输出固定为 128 题。
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "data" / "eval" / "eval_set_v0.2.jsonl"
OUT = ROOT / "data" / "eval" / "eval_set_v1.0.jsonl"
SPECS = ROOT / "data" / "structured" / "gear_specs.csv"

# question, exact model substring, required field, optional explicit gap
DIRECT = [
    ("安踏欧文一多重", "KAI 1 黑武士", "weight_g", None),
    ("山野经典3.0防水多少", "山野经典 3.0", "waterproof_mm", None),
    ("伯希和冲锋衣透湿指数", "山野经典 3.0", "breathability_g", None),
    ("北极狼睡袋充绒量多少", "具体型号未确认", "fill_weight_g", None),
    ("玛丁图背包容量多少", "玛丁图", "capacity_l", None),
    ("玛丁图背包多重", "玛丁图", "weight_g", "未记录整件重量"),
    ("北极狼睡袋多重", "具体型号未确认", "weight_g", "未记录整件重量"),
    ("防水15000以上的冲锋衣", "山野经典 3.0", "waterproof_mm", None),
    ("Spark Down 45 Regular睡袋多重", "Spark Down Sleeping Bag 45°F / Regular", "weight_g", None),
    ("Spark Pro 30 Long睡袋充绒量多少", "Spark Pro Down Sleeping Bag 30°F / Long", "fill_weight_g", None),
    ("Boab 15 Regular睡袋舒适温标多少", "Boab Synthetic Sleeping Bag 15°F / Regular", "comfort_temp_c", None),
    ("Hamelin 30 Regular睡袋多重", "Hamelin Synthetic Sleeping Bag 30°F / Regular", "weight_g", None),
    ("Circuit 30 Regular睡袋充绒量多少", "Circuit Down Sleeping Bag 30°F / Regular", "fill_weight_g", None),
    ("Traveller 45 Regular睡袋舒适温标多少", "Traveller Down Sleeping Bag 45°F / Regular", "comfort_temp_c", None),
    ("Trek 15 Regular睡袋极限温标多少", "Trek Down Sleeping Bag 15°F / Regular", "limit_temp_c", None),
    ("Alpine -20 Regular睡袋多重", "Alpine Down Sleeping Bag -20°F / Regular", "weight_g", None),
    ("Ether Light XR Regular睡垫多重", "Ether Light XR Insulated Air Sleeping Pad Regular", "weight_g", None),
    ("Ultralight XR Large睡垫多重", "Ultralight XR Insulated Air Sleeping Pad Large", "weight_g", None),
]

# question, category, field, op, value；gold 取与 SQL 同口径排序的前 5 行
THRESHOLDS = [
    ("舒适温标0度以下的睡袋", "sleeping_bag", "comfort_temp_c", "<=", 0),
    ("极限温标-10度以下的睡袋", "sleeping_bag", "limit_temp_c", "<=", -10),
    ("重量500克以内的睡袋", "sleeping_bag", "weight_g", "<=", 500),
    ("充绒量500以上的睡袋", "sleeping_bag", "fill_weight_g", ">=", 500),
    ("重量600克以内的睡垫", "sleeping_pad", "weight_g", "<=", 600),
    ("充绒量1000以上的睡袋", "sleeping_bag", "fill_weight_g", ">=", 1000),
]

COLLOQUIAL = [
    ("那睡袋够不够", "格聂八月夜间多少度", "体感约0度", "格聂八月睡袋够不够", ["gn-gear-01"], "指代"),
    ("冲锋衣怎么样", "格聂穿篮球鞋表现怎样", "进水微打滑不磨脚", "格聂冲锋衣表现怎么样", ["gn-gear-02"], "指代"),
    ("天梯呢", "南太行三天路线怎么走", "马武寨到韩口", "南太行天梯难走吗", ["nth-route-02"], "指代"),
    ("装备怎么带", "武功山十二月夜里多少度", "约10度有风", "武功山十二月装备怎么带", ["wg-gear-01"], "指代"),
    ("鞋子表现呢", "南太行大雨大风怎么应对", "找掩体等雨停", "南太行鞋子表现怎么样", ["nth-gear-02"], "指代"),
    ("队友失温怎么处理", "格聂高反有什么症状", "头痛眼胀水肿", "格聂队友失温怎么处理", ["gn-risk-01"], "指代"),
    ("补给方便吗", "武功山两天路线怎么走", "龙山村到吊马庄", "武功山补给方便吗", ["wg-faq-01"], "省略"),
    ("花了多少钱", "南太行怎么去起点", "打车约70元每人", "南太行交通和门票多少钱", ["nth-faq-01"], "省略"),
    ("在哪能下撤", "格聂每天走多少公里", "每天18公里", "格聂在哪里能下撤", ["gn-route-02"], "省略"),
    ("几点下", "格聂八月雨多吗", "每天下午到傍晚有雨", "格聂八月一般几点下雨", ["gn-climate-02"], "省略"),
    ("有雾吗", "南太行八月夜里多少度", "约12度", "南太行八月有雾吗", ["nth-climate-01"], "省略"),
    ("有磨脚吗", "武功山穿篮球鞋打滑吗", "干路面没有明显打滑", "武功山篮球鞋磨脚吗", ["wg-gear-02"], "省略"),
    ("武功山也够吗", "格聂这套睡袋够吗", "格聂不够", "武功山同一套睡袋够吗", ["wg-gear-01"], "切换对象"),
    ("南太行那次呢", "武功山冲锋衣表现怎样", "晴天只验证防风", "南太行冲锋衣表现怎样", ["nth-gear-01"], "切换对象"),
    ("格聂有下撤点吗", "南太行天梯难吗", "雨天较难", "格聂有哪些下撤点", ["gn-route-02"], "切换对象"),
    ("武功山呢", "格聂补给方便吗", "只有营地和村子有", "武功山补给方便吗", ["wg-faq-01"], "切换对象"),
    ("南太行失温呢", "武功山有发生高反失温吗", "本次没有", "南太行失温怎么处理", ["nth-risk-01"], "切换对象"),
    ("格聂几点下", "南太行下午有阵雨吗", "14到19点", "格聂一般几点下雨", ["gn-climate-02"], "切换对象"),
]


def main() -> None:
    rows = list(csv.DictReader(SPECS.open(encoding="utf-8-sig")))
    base = [json.loads(line) for line in BASE.open(encoding="utf-8") if line.strip()]
    assert len(base) == 86
    cases = []
    for question, model_part, field, gap in DIRECT:
        matched = [r for r in rows if r["model"] == model_part or model_part in r["brand"]]
        assert len(matched) == 1, (question, len(matched))
        row = matched[0]
        cases.append({"question": question, "gold_specs": [row["model"]],
                      "spec_fields": [field], "gold_gap": gap,
                      "gold_answer": f"{row['model']} {field}={row[field] or '未记录'}；{row['source_url']}"})
    for question, category, field, op, value in THRESHOLDS:
        def ok(r):
            if r["category"] != category or not r[field]:
                return False
            return float(r[field]) <= value if op == "<=" else float(r[field]) >= value
        matched = sorted((r for r in rows if ok(r)), key=lambda r: (r["brand"], r["model"]))[:5]
        assert matched, question
        cases.append({"question": question, "gold_specs": [r["model"] for r in matched],
                      "spec_fields": [field], "gold_gap": None,
                      "gold_answer": "；".join(f"{r['model']}={r[field]}" for r in matched)})
    assert len(cases) == 24
    output = list(base)
    for i, case in enumerate(cases, 87):
        output.append({"id": f"E{i:03d}", "type": "spec", "gold_docs": [],
                       "must_refuse": False, "difficulty": "medium", **case})
    for i, (question, hq, ha, rewritten, docs, kind) in enumerate(COLLOQUIAL, 111):
        output.append({"id": f"E{i:03d}", "question": question, "type": "colloquial",
                       "history": [{"role": "user", "content": hq},
                                   {"role": "assistant", "content": ha}],
                       "rewritten_question": rewritten, "gold_docs": docs,
                       "gold_answer": "答案须与改写后的问题及指定实测文档一致",
                       "must_refuse": False, "difficulty": "medium", "note": kind})
    assert len(output) == 128
    with OUT.open("w", encoding="utf-8") as f:
        for case in output:
            f.write(json.dumps(case, ensure_ascii=False) + "\n")
    print(f"wrote {OUT} cases={len(output)} spec=24 colloquial=18")


if __name__ == "__main__":
    main()
