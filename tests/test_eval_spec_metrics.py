"""spec 指标独立于 doc Recall，避免参数题被错误记成 0 召回。"""

from src.eval.metrics import spec_stats


def test_spec_stats_only_counts_spec_and_uses_spec_ok():
    results = [{"type": "spec", "spec_ok": True},
               {"type": "spec", "spec_ok": False},
               {"type": "fact", "spec_ok": None}]
    assert spec_stats(results) == {"spec_accuracy": 0.5, "spec_n": 2}
