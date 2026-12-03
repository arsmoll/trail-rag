"""参数路由的判定边界：只有命中才作答，未命中一律交回主链。"""

from __future__ import annotations

from src.retrieval.spec_query import SpecQuery
from src.retrieval.spec_router import answer_from_specs, is_spec_question


def test_pure_route_question_is_not_spec():
    assert not is_spec_question(SpecQuery())  # 无条件无型号


def test_model_only_is_spec():
    assert is_spec_question(SpecQuery(model="KAI 1"))


def test_miss_returns_none(monkeypatch):
    monkeypatch.setattr("src.retrieval.spec_router.query_specs", lambda q: [])
    assert answer_from_specs("防水15000以上的冲锋衣") is None


def test_hit_returns_text_with_source(monkeypatch):
    rows = [{"brand": "安踏", "model": "KAI 1 黑武士", "category": "shoes",
             "weight_g": 330, "waterproof_mm": None, "breathability_g": None,
             "comfort_temp_c": None, "limit_temp_c": None, "capacity_l": None,
             "source_url": "https://example.com/spec"}]
    monkeypatch.setattr("src.retrieval.spec_router.query_specs", lambda q: rows)
    text = answer_from_specs("安踏欧文一多重")
    assert "330g" in text
    assert "https://example.com/spec" in text


def test_judgement_question_never_uses_spec_table(monkeypatch):
    """'够不够'是体验判断，必须留给主线语料；参数表只答表里有的数字。"""
    called = []
    monkeypatch.setattr("src.retrieval.spec_router.query_specs",
                        lambda q, *a: called.append(q) or [{"model": "x"}])
    for q in ("格聂八月带舒适温标5℃的睡袋够不够",
              "武功山这套睡袋够用吗",
              "南太行要不要带抓绒内胆"):
        assert answer_from_specs(q) is None, q
    assert called == []  # 判断类问题连库都不该查


def test_plain_spec_question_still_routes(monkeypatch):
    rows = [{"brand": "Sea to Summit", "model": "Spark Down Sleeping Bag 45°F / Regular",
             "category": "sleeping_bag", "weight_g": 363, "fill_weight_g": 150,
             "waterproof_mm": None, "breathability_g": None, "comfort_temp_c": 11.0,
             "limit_temp_c": 7.0, "capacity_l": None, "source_url": "u"}]
    monkeypatch.setattr("src.retrieval.spec_router.query_specs", lambda q, *a: rows)
    assert "weight_g=363g" in answer_from_specs("Spark Down 45 Regular睡袋多重")


def test_asked_field_missing_reports_gap(monkeypatch):
    """背包只有容量、没有自重，问"多重"要明说缺自重，不能拿容量顶替。"""
    rows = [{"brand": "玛丁图", "model": "70L（货号未确认）", "category": "backpack",
             "weight_g": None, "fill_weight_g": None, "waterproof_mm": None,
             "breathability_g": None, "comfort_temp_c": None, "limit_temp_c": None,
             "capacity_l": 70.0, "source_url": "local://self/gn-gear-02"}]
    monkeypatch.setattr("src.retrieval.spec_router.query_specs", lambda q: rows)
    text = answer_from_specs("玛丁图背包多重")
    assert "未记录整件重量" in text
    assert "weight_g=" not in text
    text = answer_from_specs("玛丁图背包容量多少")
    assert "capacity_l=70.0L" in text


def test_fill_weight_answered_but_total_weight_not(monkeypatch):
    rows = [{"brand": "北极狼", "model": "具体型号未确认", "category": "sleeping_bag",
             "weight_g": None, "fill_weight_g": 1050, "waterproof_mm": None,
             "breathability_g": None, "comfort_temp_c": 5.0, "limit_temp_c": -20.0,
             "capacity_l": None, "source_url": "local://self/gn-gear-01"}]
    monkeypatch.setattr("src.retrieval.spec_router.query_specs", lambda q: rows)
    assert "fill_weight_g=1050g" in answer_from_specs("北极狼睡袋充绒量多少")
    gap = answer_from_specs("北极狼睡袋多重")
    assert "未记录整件重量" in gap  # 1050g 是充绒量，不是总重
    assert "；weight_g=" not in gap  # 防止子串误匹配 fill_weight_g


def test_route_question_short_circuits(monkeypatch):
    called = {"n": 0}

    def fake(_q):
        called["n"] += 1
        return []

    monkeypatch.setattr("src.retrieval.spec_router.query_specs", fake)
    assert answer_from_specs("格聂八月睡袋够不够") is None
    assert called["n"] == 0  # 非参数问题不该打数据库
