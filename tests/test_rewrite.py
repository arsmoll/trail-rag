"""查询改写的回退与双路检索边界，不调用真实 LLM。"""

from src.models import Hit
from src.retrieval.rewrite import dual_search, merge_hits, rewrite_query


class FakeLLM:
    def __init__(self, text="", error=False):
        self.text = text
        self.error = error

    def chat(self, messages):
        if self.error:
            raise RuntimeError("network down")
        return self.text


HISTORY = [{"question": "格聂八月睡袋够吗", "answer": "不够"}]


def test_no_history_returns_original_without_llm():
    assert rewrite_query("那这个呢", None, FakeLLM("错误改写")) == "那这个呢"


def test_rewrite_success_strips_prefix_and_quotes():
    llm = FakeLLM('改写结果："南太行八月睡袋够吗"')
    assert rewrite_query("那这个呢", HISTORY, llm) == "南太行八月睡袋够吗"


def test_empty_long_multiline_and_error_all_fallback():
    for text in ("", "一" * 51, "第一行\n第二行"):
        assert rewrite_query("这个呢", HISTORY, FakeLLM(text)) == "这个呢"
    assert rewrite_query("这个呢", HISTORY, FakeLLM(error=True)) == "这个呢"


def hit(cid, rerank=0.0, rrf=0.0):
    return Hit(chunk_id=cid, parent_id=cid, doc_id=f"d{cid}", text="x",
               parent_text="x", rerank_score=rerank, rrf_score=rrf)


def test_merge_dedupes_and_keeps_best_score():
    merged = merge_hits([hit(1, .2), hit(2, .1)], [hit(1, .8), hit(3, .7)], 5)
    assert [h.chunk_id for h in merged] == [1, 3, 2]
    assert merged[0].rerank_score == .8


class FakeRetriever:
    def search(self, query, flt, cfg):
        if query == "原问":
            return [hit(1, .1)], .4
        return [hit(1, .9), hit(2, .8)], .6


class Cfg:
    rerank_top_n = 5


def test_dual_search_runs_original_and_rewrite_and_merges():
    hits, top = dual_search("原问", "改写问", FakeRetriever(), None, Cfg())
    assert [h.chunk_id for h in hits] == [1, 2]
    assert hits[0].rerank_score == .9
    assert top == .6


def test_same_query_only_searches_once():
    hits, top = dual_search("原问", "原问", FakeRetriever(), None, Cfg())
    assert [h.chunk_id for h in hits] == [1]
    assert top == .4
