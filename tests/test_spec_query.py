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
