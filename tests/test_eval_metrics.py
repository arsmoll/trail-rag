"""评测指标公式测试：口径固定，改动必须先改 05 文档。"""

import pytest

from src.eval.metrics import citation_stats, mrr, p95, recall_at_k, refuse_metrics


def test_recall_at_5_counts_doc_hits():
    hits = [["gn-a", "wg-b"], ["nth-c"], ["gn-d"]]
    gold = [["wg-b"], ["nth-c", "gn-x"], ["gn-a"]]
    assert recall_at_k(hits, gold, 5) == pytest.approx(2 / 3)


def test_recall_respects_k():
    hits = [["x", "x", "x", "x", "x", "gn-a"]]
    assert recall_at_k(hits, [["gn-a"]], k=5) == 0.0
    assert recall_at_k(hits, [["gn-a"]], k=6) == 1.0


def test_mrr_first_hit_scores_one():
    assert mrr([["gn-a", "wg-b"]], [["gn-a"]]) == 1.0
    assert mrr([["wg-b", "gn-a"]], [["gn-a"]]) == 0.5


def test_refuse_metrics_split_denominators():
    results = [
        {"must_refuse": True, "refused": True},
        {"must_refuse": True, "refused": False},
        {"must_refuse": False, "refused": True},
        {"must_refuse": False, "refused": False},
        {"must_refuse": False, "refused": False},
    ]
    m = refuse_metrics(results)
    assert m["refuse_rate"] == 0.5
    assert m["false_refuse_rate"] == pytest.approx(1 / 3)


def test_p95_uses_near_index_not_average():
    assert p95(list(range(1, 21))) == 19


def test_gap_answer_ok_not_counted_as_missed_refusal():
    """v0.2 口径：有缺口篇的边界题被答了且说了"没有记录"，不算漏拒、也不算误拒。"""
    results = [
        {"must_refuse": True, "refused": True, "boundary_kind": "must_refuse"},
        {"must_refuse": False, "refused": False, "boundary_kind": "gap_answer_ok",
         "answer": "资料里没有记录格聂十月夜里的温度。"},
        {"must_refuse": False, "refused": False, "boundary_kind": "gap_answer_ok",
         "answer": "十月大约 3℃。"},          # 没提"没有记录"→ 不算通过
        {"must_refuse": False, "refused": True, "boundary_kind": "gap_answer_ok",
         "answer": ""},
        {"must_refuse": False, "refused": False, "boundary_kind": "", "answer": "x"},
    ]
    m = refuse_metrics(results)
    assert m["refuse_rate"] == 1.0            # 分母只剩真该拒的
    assert m["false_refuse_rate"] == 0.0      # gap 题被拒不进误拒分母
    assert m["gap_n"] == 3
    assert m["gap_answer_rate"] == pytest.approx(1 / 3)
    assert m["gap_refused"] == 1


def test_citation_stats_weak_not_counted_as_pass():
    s = citation_stats([{"cite_pass": 3, "cite_weak": 1, "cite_fail": 0}])
    assert s["citation_accuracy"] == 0.75
    assert s["cite_total"] == 4
