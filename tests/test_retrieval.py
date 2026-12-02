"""检索层纯函数测试：不加载模型、不连数据库。"""

from src.config import ABLATION, cfg
from src.ingest.metadata import season_covers
from src.models import Hit
from src.retrieval.search import Retriever, guard, should_refuse


def _hit(score: float) -> Hit:
    return Hit(chunk_id=1, parent_id=1, doc_id="gn-gear-01", text="t", parent_text="t",
               rerank_score=score)


def test_rrf_ranks_first_in_both_lists_highest():
    vec = [(1, 0.9), (2, 0.8)]
    bm = [(2, 12.0), (3, 8.0)]
    fused = dict(Retriever.rrf(vec, bm, 60))
    assert fused[2] > fused[1] > fused[3]
    # 单路出现的也必须保留，不能丢
    assert set(fused) == {1, 2, 3}


def test_rrf_k_dampens_gap():
    vec = [(1, 0.9), (2, 0.8)]
    bm: list = []
    small_k = dict(Retriever.rrf(vec, bm, 1))
    big_k = dict(Retriever.rrf(vec, bm, 60))
    assert small_k[1] - small_k[2] > big_k[1] - big_k[2]


def test_season_interval_matching():
    assert season_covers("6-8月", "8月")
    assert season_covers("10-11月", "10月")
    assert season_covers("12-2月", "1月")      # 跨年区间
    assert season_covers("全年", "8月")
    assert season_covers("multi", "8月")       # 多季语料放行
    assert not season_covers("6-8月", "10月")


def test_guard_refuses_on_low_vector_score():
    hits = [_hit(0.9)]
    assert guard(hits, 0.2)[0]
    assert should_refuse(0.2)


def test_guard_refuses_on_low_rerank_even_if_vector_high():
    """域外问题实测：向量分 0.49 高于 0.35 阈值，但重排分只有 0.11。"""
    hits = [_hit(0.11)]
    refuse, why = guard(hits, 0.49)
    assert refuse and "重排分" in why


def test_guard_passes_good_hit():
    hits = [_hit(0.97)]
    assert guard(hits, 0.66) == (False, "")


def test_guard_off_in_c0():
    c0 = cfg.with_preset("C0")
    assert not guard([_hit(0.01)], 0.01, c0)[0]


def test_ablation_presets_only_toggle_intended_switch():
    """C3→C4v 只加校验，C3→C4g 只加拒答，各自只差一个开关。"""
    c3 = cfg.with_preset("C3")
    assert c3.with_preset("C4v").use_verify and not c3.with_preset("C4v").use_guard
    assert c3.with_preset("C4g").use_guard and not c3.with_preset("C4g").use_verify
    assert ABLATION["C4"]["use_verify"] and ABLATION["C4"]["use_guard"]
