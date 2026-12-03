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


def test_route_question_short_circuits(monkeypatch):
    called = {"n": 0}

    def fake(_q):
        called["n"] += 1
        return []

    monkeypatch.setattr("src.retrieval.spec_router.query_specs", fake)
    assert answer_from_specs("格聂八月睡袋够不够") is None
    assert called["n"] == 0  # 非参数问题不该打数据库
