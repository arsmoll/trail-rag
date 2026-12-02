"""Step 0 的最小回归测试：配置契约不能悄悄漂。"""

import pytest

from src.config import ABLATION, cfg


def test_chunk_contract():
    assert cfg.chunk_child_size < cfg.chunk_parent_size
    assert cfg.chunk_overlap < cfg.chunk_child_size


def test_threshold_order():
    assert cfg.citation_weak < cfg.citation_pass
    assert cfg.refuse_threshold > 0


def test_preset_c0_is_plain_baseline():
    c0 = cfg.with_preset("C0")
    assert c0.use_parent_child is False
    assert c0.use_bm25 is False
    assert c0.use_rerank is False
    assert c0.use_verify is False
    assert c0.use_guard is False


def test_preset_full_is_all_on():
    c4 = cfg.with_preset("C4")
    assert all(c4.model_dump()[k] is True for k in ABLATION["C4"])


def test_preset_does_not_mutate_global():
    before = cfg.use_bm25
    cfg.with_preset("C0")
    assert cfg.use_bm25 == before


def test_preset_split_rows_differ_by_one_switch():
    """C4v 与 C4g 应当只差一个开关，这是修掉"C4 同改两变量"的关键。"""
    c4v = ABLATION["C4v"]
    c4g = ABLATION["C4g"]
    diff = [k for k in c4v if c4v[k] != c4g[k]]
    assert diff == ["use_verify", "use_guard"]


def test_unknown_preset_raises():
    with pytest.raises(KeyError):
        cfg.with_preset("C9")
