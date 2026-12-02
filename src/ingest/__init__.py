"""ingest 子包：解析 → 清洗 → 元数据。"""

from __future__ import annotations

from pathlib import Path

CORPUS_SUFFIXES = {".md", ".markdown", ".txt", ".pdf"}
# 以下划线开头的是模板/示例，README 是说明文件，都不进语料
EXCLUDED_STEMS = {"readme", "_frontmatter模板"}


def iter_corpus_files(root: Path) -> list[Path]:
    """只返回真正的语料文件：排除模板、说明文档。"""
    files: list[Path] = []
    for p in root.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in CORPUS_SUFFIXES:
            continue
        if p.stem.startswith("_") or p.stem.lower() in EXCLUDED_STEMS:
            continue
        files.append(p)
    return sorted(files)
