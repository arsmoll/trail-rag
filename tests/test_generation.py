"""生成链测试：用假 LLM 与假重排，不联网、不连库。"""

from src.config import cfg
from src.generation.prompt import build_messages, degrade_answer
from src.generation.verify import MARK_RE, cited_indices, split_claims, verify
from src.models import CitationReport, Hit


def _hit(doc="gn-gear-01", text="睡袋舒适温标 5℃，实际体感约 0℃。"):
    return Hit(chunk_id=1, parent_id=1, doc_id=doc, text=text, parent_text=text,
               vec_score=0.6, rerank_score=0.9,
               meta={"embed_text": f"{doc}\n{text}", "route": "格聂牧场", "season": "8月",
                     "evidence_type": "personal_field"})


class FakeReranker:
    def __init__(self, score: float):
        self.score = score
        self.calls = 0

    def predict(self, pairs):
        self.calls += 1
        return [self.score] * len(pairs)


def test_split_claims_only_keeps_cited_sentences():
    a = "睡袋不够。[1] 温度约 0℃。[1] 顺便说一句。[1]"
    assert len(split_claims(a)) == 3
    assert MARK_RE.sub("", split_claims(a)[0]).strip() == "睡袋不够。"


def test_citation_index_out_of_range_ignored():
    assert cited_indices("依据 [1][9]", n_hits=3) == [1]


def test_verify_all_pass():
    r = verify("睡袋舒适温标 5℃。[1]", [_hit()], FakeReranker(0.9))
    assert r.citations[0].verdict == "pass"
    assert r.fail_ratio == 0.0


def test_verify_flags_unsupported_claim():
    r = verify("这条线夏天很安全。[1]", [_hit()], FakeReranker(0.2))
    assert r.citations[0].verdict == "fail"
    assert r.fail_ratio == 1.0


def test_verify_marks_uncited_sentence_as_fail():
    r = verify("没有角标的句子。", [_hit()], FakeReranker(0.9))
    assert r.citations and r.citations[0].verdict == "fail"


def test_prompt_contains_sources_and_question():
    msgs = build_messages("睡袋够不够", [_hit()])
    user = msgs[1]["content"]
    assert "[1] 来源：gn-gear-01" in user
    assert "本人实测" in user and "睡袋够不够" in user
    assert "资料里没有记录" in msgs[0]["content"]


def test_retry_prompt_carries_bad_claims():
    msgs = build_messages("q", [_hit()], bad_claims=["这条线夏天很安全。"])
    assert "找不到资料支撑" in msgs[1]["content"]


def test_degrade_answer_quotes_without_conclusion():
    a = degrade_answer([_hit()], CitationReport())
    assert a.degraded and "[1]" in a.answer and a.confidence == "low"


def test_verify_falls_back_to_parent_block():
    """结论只写在父块里时，不能被子块的低分误判成编造。"""
    class ParentAware:
        def predict(self, pairs):
            return [0.95 if text == "父块完整语境" else 0.30 for _, text in pairs]

    h = _hit()
    h.parent_text = "父块完整语境"
    r = verify("这套睡袋不够用。[1]", [h], ParentAware())
    assert r.citations[0].verdict == "pass"
    assert r.citations[0].score == 0.95


def test_gap_statement_is_exempt_not_fail():
    """「资料里没有记录X」是诚实缺口语，不该被算成编造。"""
    r = verify("资料里没有记录帐篷型号。", [_hit()], FakeReranker(0.9))
    assert r.citations[0].verdict == "exempt"
    assert r.fail_ratio == 0.0
    assert r.exempt == 1


def test_redundant_marker_not_counted_as_fail():
    """一句挂了两条资料，一条撑得住、另一条撑不住：这句不算编造，多余角标单独记。"""
    class TwoDoc:
        def predict(self, pairs):
            return [0.9 if text.startswith("gn-gear-01") else 0.05 for _, text in pairs]

    h1, h2 = _hit(), _hit(doc="wg-gear-01", text="另一个文档，与睡袋无关。")
    r = verify("这套睡袋不够用。[1][2]", [h1, h2], TwoDoc())
    assert r.failed == 0 and r.fail_ratio == 0.0
    assert r.redundant == 1


def test_ablation_verify_off_still_returns_answer():
    c0 = cfg.with_preset("C0")
    assert not c0.use_verify and not c0.use_guard
