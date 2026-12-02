"""解析 / 清洗 / 元数据 的单元测试（04 文档 Step 2 要求的 3 个用例 + 边界）。"""

from pathlib import Path

import pytest

from src.config import cfg
from src.ingest.cleaner import (clean_document, compress_blank_lines,
                               drop_running_headers, fix_chinese_linebreaks)
from src.ingest.metadata import (detect_altitude, detect_season, extract,
                                 normalize_route, season_covers)
from src.ingest.parser import ParseError, parse, parse_frontmatter


SAMPLE = """---
title: 格聂8月睡眠系统实测
route: 格聂牧场
season: 8月
altitude: 3800-4500
category: gear
source_url: local://self/genie-2026-8
collected_at: 2026-12-05
evidence_type: personal_field
sample_size: 1
tags: [格聂之眼, 蛋巢垫]
---

# 格聂8月睡眠系统实测

## 当时条件

2026 年 8 月 9 日至 13 日，格聂 C 线。

## 实测记录

### 温度

夜间帐内明显低于零度。

```python
# 这段不是标题
print(1)
```

### 睡垫

仅带一条蛋巢垫。
"""


@pytest.fixture()
def sample_md(tmp_path: Path) -> Path:
    p = tmp_path / "gn-gear-01.md"
    p.write_text(SAMPLE, encoding="utf-8")
    return p


def test_parse_frontmatter_list_and_scalar():
    fm = parse_frontmatter("route: 格聂牧场\ntags: [a, b, c]\nsample_size: 1")
    assert fm["route"] == "格聂牧场"
    assert fm["tags"] == ["a", "b", "c"]
    assert fm["sample_size"] == "1"


def test_parse_markdown_sections(sample_md: Path):
    doc = parse(sample_md)
    assert doc.id == "gn-gear-01"
    assert doc.title == "格聂8月睡眠系统实测"
    assert doc.meta.route == "格聂牧场"
    assert doc.meta.sample_size == 1
    paths = [s.path for s in doc.sections]
    assert "格聂8月睡眠系统实测/当时条件" in paths
    assert "格聂8月睡眠系统实测/实测记录/温度" in paths
    # 空章节（只有标题没有正文）应被跳过
    assert not any(s.heading == "格聂8月睡眠系统实测" for s in doc.sections)
    # 代码块里的 # 不能变成标题
    assert not any("这段不是标题" in p for p in paths)


def test_parse_unsupported_suffix(tmp_path: Path):
    p = tmp_path / "x.docx"
    p.write_text("x", encoding="utf-8")
    with pytest.raises(ParseError):
        parse(p)


def test_fix_chinese_linebreaks():
    text = "这是一段被折断的\n文字，应该接回去。\n\n## 标题\n换行在标题前要保留"
    out = fix_chinese_linebreaks(text)
    assert "这是一段被折断的文字，应该接回去。" in out
    assert "## 标题" in out
    assert "换行在标题前要保留" in out


def test_cleaner_is_idempotent():
    doc = parse(Path(cfg.raw_dir / "genie" / "gn-gear-01.md")) \
        if (cfg.raw_dir / "genie" / "gn-gear-01.md").exists() else None
    if doc is None:
        pytest.skip("本地语料不存在")
    once = "\n".join(s.content for s in clean_document(doc).sections)
    twice = "\n".join(s.content for s in clean_document(doc).sections)
    assert once == twice


def test_drop_running_headers():
    pages = [f"正文第{i}页内容\n某某户外公众号" for i in range(1, 5)]
    cleaned = drop_running_headers(pages)
    assert all("某某户外公众号" not in p for p in cleaned)


def test_compress_blank_lines():
    assert compress_blank_lines("a\n\n\n\nb\n") == "a\n\nb"


def test_metadata_route_alias():
    assert normalize_route("unknown", "这次去了冷谷寺和格聂之眼") == "格聂牧场"
    assert normalize_route("武功山") == "武功山"
    assert normalize_route("四姑娘山") == "unknown"


def test_metadata_season_and_altitude():
    assert detect_season("6-8 月降水集中") == "6-8月"
    assert detect_season("10 月夜里很冷") == "10月"
    assert detect_season("五月和八月都去过") == "multi"
    assert detect_altitude("营地海拔 3,832 米到 4,288 米") == "3832-4288"
    assert detect_altitude("没有海拔信息") == "unknown"


def test_metadata_category_fallback():
    from src.models import Meta
    m = extract("夜间温度很低，帐内结霜，风力 5 级", Meta())
    assert m.category == "climate"
    m2 = extract("睡袋舒适温标 5℃，蛋巢垫 R 值不够", Meta(category="gear"))
    assert m2.category == "gear"


def test_season_covers():
    assert season_covers("8月", 8)
    assert not season_covers("8月", 10)
    assert season_covers("6-8月", 7)
    assert season_covers("multi", 3)
    assert season_covers("unknown", 12)
    assert season_covers("全年", 1)
