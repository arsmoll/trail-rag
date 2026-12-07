"""结构化参数查询的单元测试：白名单、口语解析、SQL 不可注入。

不连数据库（用 mock 验证生成的 SQL 结构与参数绑定）。
"""

from __future__ import annotations

import pytest

from src.retrieval.spec_query import (
    Condition,
    SpecQuery,
    format_rows,
    parse_question,
    query_specs,
)


def test_parse_waterproof():
    q = parse_question("防水15000以上的冲锋衣")
    assert q.category == "shell_jacket"
    assert len(q.conditions) == 1
    c = q.conditions[0]
    assert (c.field, c.op, c.value) == ("waterproof_mm", ">=", 15000.0)


def test_parse_weight_defaults_to_less():
    q = parse_question("重量 400 克以内的鞋")
    assert q.conditions[0].op == "<="
    assert q.conditions[0].field == "weight_g"
    assert q.category == "shoes"


def test_parse_two_conditions():
    q = parse_question("防水 10000 以上、透湿 9700 以上的硬壳")
    assert len(q.conditions) == 2
    assert {c.field for c in q.conditions} == {"waterproof_mm", "breathability_g"}
    assert q.category == "shell_jacket"


def test_parse_model_alias():
    assert parse_question("安踏欧文一多重").model == "KAI 1"
    assert parse_question("黑武士鞋重不重").model == "KAI 1 黑武士"
    assert parse_question("推荐一件冲锋衣").model is None


def test_parse_negative_temperature_condition():
    q = parse_question("极限温标-10度以下的睡袋")
    assert (q.conditions[0].field, q.conditions[0].op, q.conditions[0].value) == \
        ("limit_temp_c", "<=", -10.0)


def test_parse_fill_weight_is_not_total_weight():
    """"充绒量1050g"必须落到 fill_weight_g，绝不能当成整件重量。"""
    q = parse_question("北极狼睡袋充绒量1050")
    assert len(q.conditions) == 1
    c = q.conditions[0]
    assert c.field == "fill_weight_g"
    assert c.value == 1050.0


def test_fill_weight_alias_ordered_before_weight():
    """"充绒量"里含"重量"，正则必须把长别名放前面，否则会被截成 weight_g。"""
    assert parse_question("充绒量1000").conditions[0].field == "fill_weight_g"
    assert parse_question("重量1000").conditions[0].field == "weight_g"


def test_parse_new_model_aliases():
    assert parse_question("山野经典3.0防水多少").model == "山野经典 3.0"
    assert parse_question("经典3.0冲锋衣").model == "山野经典 3.0"
    assert parse_question("玛丁图背包多重").model == "玛丁图"
    assert parse_question("Mardingtop 70L").model == "玛丁图"


def test_parse_public_model_variant():
    q = parse_question("Spark Down 45 Regular睡袋多重")
    assert q.model == "Spark Down Sleeping Bag"
    assert q.variant == "45°F / Regular"
    q2 = parse_question("Spark Pro 30 Long睡袋重量")
    assert q2.model == "Spark Pro Down Sleeping Bag"
    assert q2.variant == "30°F / Long"
    q3 = parse_question("Ether Light XR Regular睡垫多重")
    assert q3.variant == "Regular"  # 中文紧跟英文时不能用 \b 判边界


def test_parse_no_condition_is_empty():
    q = parse_question("推荐一件冲锋衣")
    assert q.conditions == []
    assert q.category == "shell_jacket"


def test_unknown_field_rejected():
    with pytest.raises(ValueError):
        Condition("drop_table", ">=", 1)


def test_unknown_op_rejected():
    with pytest.raises(ValueError):
        Condition("waterproof_mm", "; DROP TABLE gear_specs; --", 1)


class _FakeCur:
    def __init__(self):
        self.executed = None
        self.description = []

    def execute(self, stmt, params):
        self.executed = (stmt.as_string(None) if hasattr(stmt, "as_string") else str(stmt), params)

    def fetchall(self):
        return []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _FakeConn:
    def __init__(self, cur):
        self._cur = cur

    def cursor(self):
        return self._cur

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_sql_is_whitelisted_and_bound(monkeypatch):
    cur = _FakeCur()
    monkeypatch.setattr("src.retrieval.spec_query.psycopg.connect", lambda dsn: _FakeConn(cur))
    query_specs(SpecQuery(conditions=[Condition("waterproof_mm", ">=", 15000)],
                          category="shell_jacket"))
    stmt, params = cur.executed
    assert '"waterproof_mm" >= %s' in stmt
    assert "category = %s" in stmt
    assert params == [15000.0, "shell_jacket", 5]


def test_model_alias_matches_brand_too(monkeypatch):
    """"北极狼"是品牌，而该行 model 为"具体型号未确认"，只查 model 会漏行。"""
    cur = _FakeCur()
    monkeypatch.setattr("src.retrieval.spec_query.psycopg.connect", lambda dsn: _FakeConn(cur))
    query_specs(SpecQuery(model="北极狼"))
    stmt, params = cur.executed
    assert "model ILIKE %s OR brand ILIKE %s" in stmt
    assert params[:2] == ["%北极狼%", "%北极狼%"]


def test_model_condition_is_bound_not_concatenated(monkeypatch):
    cur = _FakeCur()
    monkeypatch.setattr("src.retrieval.spec_query.psycopg.connect", lambda dsn: _FakeConn(cur))
    evil = "x'; DROP TABLE gear_specs; --"
    query_specs(SpecQuery(model=evil))
    stmt, params = cur.executed
    assert evil not in stmt
    assert "%x'; DROP TABLE gear_specs; --%" in params


def test_format_rows_empty():
    assert format_rows([]) == ""


def test_format_rows_shows_test_standard_and_fill_weight():
    """JIS 37000 与国标 10000 不可比，标准必须出现在答案文本里。"""
    rows = [{"brand": "伯希和", "model": "山野经典 3.0", "category": "shell_jacket",
             "weight_g": None, "fill_weight_g": None,
             "waterproof_mm": 37000, "breathability_g": 23000,
             "comfort_temp_c": None, "limit_temp_c": None, "capacity_l": None,
             "test_standard": "日标JIS", "evidence_type": "同型号公开标称",
             "source_url": "https://example.com/y"}]
    text = format_rows(rows)
    assert "测试标准=日标JIS" in text
    assert "证据类型=同型号公开标称" in text
    assert "weight_g" not in text  # 整件重量未知，不得拿内胆265g顶替


def test_format_rows_includes_units_and_source():
    rows = [{"brand": "伯希和", "model": "岩壳", "category": "shell_jacket",
             "weight_g": 430, "waterproof_mm": 20000, "breathability_g": 30000,
             "comfort_temp_c": None, "limit_temp_c": None, "capacity_l": None,
             "source_url": "https://example.com/x"}]
    text = format_rows(rows)
    assert "waterproof_mm=20000mmH2O" in text
    assert "weight_g=430g" in text
    assert "comfort_temp_c" not in text  # 空值不该出现
    assert "https://example.com/x" in text

def test_parse_r_value_condition():
    q = parse_question("R值4以上的睡垫")
    assert q.category == "sleeping_pad"
    assert len(q.conditions) == 1
    c = q.conditions[0]
    assert (c.field, c.op, c.value) == ("r_value", ">=", 4.0)


def test_format_rows_shows_r_value():
    text = format_rows([{"brand": "Sea to Summit", "model": "Ether Light XR", "category": "sleeping_pad",
                         "weight_g": 470, "r_value": 4.1, "source_url": "https://example.com/p"}])
    assert "R值=4.1" in text


def test_parse_fill_power_chinese_word_order():
    """'1000 蓬以上' 是数字在前的口语说法，要归一成蓬松度条件。"""
    q = parse_question("1000 蓬以上的羽绒服")
    assert q.category == "down_jacket"
    assert len(q.conditions) == 1
    c = q.conditions[0]
    assert (c.field, c.op, c.value) == ("fill_power", ">=", 1000.0)


def test_parse_fill_power_fp_suffix():
    q = parse_question("800FP 以上的羽绒服")
    c = q.conditions[0]
    assert (c.field, c.op, c.value) == ("fill_power", ">=", 800.0)


def test_model_alias_prefers_longest_match():
    """表里同时有 alpine 与 mythic alpine light，必须命中更长的那个。"""
    q = parse_question("Rab Mythic Alpine Light 多重")
    assert q.model == "Mythic Alpine Light Down Jacket"


def test_rab_jackets_in_gear_specs():
    """Rab 羽绒服必须真的在参数表里，且重量/充绒量/蓬松度三项齐全。"""
    import csv
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "data" / "structured" / "gear_specs.csv"
    rows = [r for r in csv.DictReader(path.open(encoding="utf-8-sig"))
            if r["brand"] == "Rab" and r["category"] == "down_jacket"]
    assert len(rows) >= 8
    mythic_g = next(r for r in rows if r["model"] == "Mythic G Down Jacket")
    assert (mythic_g["weight_g"], mythic_g["fill_weight_g"], mythic_g["fill_power"]) == ("277", "127", "1000")
    assert all(r["source_url"].startswith("https://rab.equipment/") for r in rows)
