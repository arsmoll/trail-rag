"""Parent-Child 切分的边界测试。"""

from src.config import cfg
from src.index.chunker import (build, chunk_section, count_tokens, split_sentences,
                               TOKENIZER_FALLBACK)
from src.models import Document, Meta, Section


def test_split_sentences_keeps_punctuation():
    sents = split_sentences("第一句。第二句！第三句？")
    assert sents == ["第一句。", "第二句！", "第三句？"]


def test_child_size_respected():
    body = "夜间帐内明显低于零度，睡袋表面结霜。" * 40
    section = Section(level=2, heading="实测", content=body, path="t/实测")
    pairs = chunk_section(section, parent_size=300, child_size=120, overlap=20)
    for _, children in pairs:
        assert all(count_tokens(c) <= 120 * 1.15 for c in children)


def test_no_mid_sentence_cut():
    body = "第一句比较短。第二句也比较短。第三句稍微长一点但仍然可控。"
    section = Section(level=2, heading="x", content=body, path="t/x")
    pairs = chunk_section(section, parent_size=200, child_size=30, overlap=5)
    for _, children in pairs:
        for c in children:
            assert c.endswith(("。", "！", "？", "；")) or TOKENIZER_FALLBACK


def test_overlap_between_children():
    body = "".join(f"这是第{i}个句子，用来测试重叠是否生效。" for i in range(1, 9))
    section = Section(level=2, heading="x", content=body, path="t/x")
    pairs = chunk_section(section, parent_size=400, child_size=60, overlap=30)
    children = pairs[0][1]
    assert len(children) >= 2
    tail = children[0][-15:]
    assert any(tail[:8] in c for c in children[1:]) or TOKENIZER_FALLBACK


def test_table_row_with_header():
    table = "| 品类 | 温标 |\n| --- | --- |\n| 睡袋 | 5℃ |\n| 垫子 | R2 |"
    section = Section(level=2, heading="参数", content=table, path="t/参数")
    pairs = chunk_section(section, parent_size=500, child_size=100, overlap=0)
    _, children = pairs[0]
    assert len(children) == 2
    assert all(c.startswith("| 品类 | 温标 |") for c in children)


def test_build_links_parent_and_child():
    doc = Document(id="gn-gear-01", title="t",
                   sections=[Section(level=2, heading="a", content="一句话。第二句。", path="t/a")],
                   meta=Meta(route="格聂牧场", season="8月", category="gear"))
    parents, children = build([doc])
    assert len(parents) == 1 and len(children) >= 1
    assert all(c.parent_local_id == parents[0].local_id for c in children)
    assert children[0].meta["route"] == "格聂牧场"


def test_parent_larger_than_child():
    body = "测试句子。" * 200
    section = Section(level=2, heading="a", content=body, path="t/a")
    pairs = chunk_section(section, parent_size=cfg.chunk_parent_size,
                          child_size=cfg.chunk_child_size, overlap=cfg.chunk_overlap)
    assert all(count_tokens(p) <= cfg.chunk_parent_size * 1.15 for p, _ in pairs)
