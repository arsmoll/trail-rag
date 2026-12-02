"""清洗：压空行、修中文断行、去重复页眉页脚。

要求幂等（clean(clean(x)) == clean(x)），可重复调用。
"""

from __future__ import annotations

import re

from src.models import Document

SENT_END = "。！？；：!?;:…"          # 行尾有这些标点 = 句子已结束，不合并
CLOSE_QUOTES = "”’」』】）》"
STRUCT_PREFIX = ("#", "-", "*", ">", "|", "1.", "2.", "3.", "•")
HEADER_MIN_PAGES = 3                 # 至少出现在 3 页才可能是页眉


def compress_blank_lines(text: str) -> str:
    """连续空行压成一个，去掉行尾空白。"""
    text = "\n".join(line.rstrip() for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _ends_sentence(line: str) -> bool:
    return bool(line) and (line[-1] in SENT_END or line[-1] in CLOSE_QUOTES)


def _starts_structure(line: str) -> bool:
    s = line.lstrip()
    if not s:
        return True
    if s.startswith(STRUCT_PREFIX):
        return True
    if s.startswith("```") or s.startswith("~~~"):
        return True
    return False


def _starts_new_unit(line: str) -> bool:
    """下一行以数字/ASCII 字母开头，视为新条目而不是被折断的续行。"""
    s = line.lstrip()
    return bool(s) and (s[0].isascii() and s[0].isalnum())


def fix_chinese_linebreaks(text: str) -> str:
    """行尾无标点 且 下一行非标题/列表/表格/数字开头 → 视为断行，合并。"""
    lines = text.splitlines()
    out: list[str] = []
    for line in lines:
        prev = out[-1] if out else None
        if (prev is not None
                and prev.strip()
                and not _ends_sentence(prev.rstrip())
                and not _starts_structure(prev)
                and not _starts_structure(line)
                and not _starts_new_unit(line)):
            out[-1] = prev.rstrip() + line.strip()
            continue
        out.append(line)
    return "\n".join(out)


def drop_running_headers(pages: list[str], min_pages: int = HEADER_MIN_PAGES) -> list[str]:
    """同一行在 >50% 页面重复出现 → 判为页眉/页脚删掉（仅 PDF 用）。"""
    if len(pages) < min_pages:
        return pages
    counter: dict[str, int] = {}
    for page in pages:
        for line in page.splitlines():
            s = line.strip()
            if s and len(s) <= 60:
                counter[s] = counter.get(s, 0) + 1

    threshold = max(min_pages, len(pages) // 2 + 1)
    repeated = {line for line, n in counter.items() if n >= threshold}

    cleaned: list[str] = []
    for page in pages:
        kept = [line for line in page.splitlines() if line.strip() not in repeated]
        cleaned.append("\n".join(kept).strip())
    return cleaned


def clean_document(doc: Document) -> Document:
    """原地清洗所有 Section 内容，返回同一个对象（幂等）。"""
    for section in doc.sections:
        text = compress_blank_lines(section.content)
        text = fix_chinese_linebreaks(text)
        text = compress_blank_lines(text)
        section.content = text
    return doc


def clean_pdf_pages(pages: list[str]) -> list[str]:
    """PDF 专用：先去页眉页脚，再压空行 + 修断行。"""
    pages = drop_running_headers(pages)
    result = []
    for page in pages:
        text = fix_chinese_linebreaks(compress_blank_lines(page))
        result.append(compress_blank_lines(text))
    return result
