"""按扩展名分派解析器，产出统一的 Document。

契约（02 文档第 3 节）：
    parse(path: str) -> Document{id, title, sections[], meta}
失败抛 ParseError，由上层记录并跳过，不影响整体。
"""

from __future__ import annotations

import re
from pathlib import Path

from src.models import Document, Meta, Section


class ParseError(Exception):
    """单文件解析失败。上层必须捕获并继续。"""


FRONTMATTER_RE = re.compile(r"^---[ \t]*\n(.*?)\n---[ \t]*\n", re.S)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")


def parse_frontmatter(block: str) -> dict:
    """极简 YAML 解析：只支持 key: value 与 key: [a, b]。

    不引入 pyyaml —— requirements 里没有它，且 frontmatter 结构已知。
    """
    data: dict = {}
    for raw in block.splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        key, value = key.strip(), value.strip()
        if value.startswith("[") and value.endswith("]"):
            inner = value[1:-1].strip()
            data[key] = [x.strip().strip("'\"") for x in inner.split(",") if x.strip()]
        elif value in ("", "null", "~", "None"):
            data[key] = ""
        else:
            data[key] = value.strip("'\"")
    return data


def _as_int(value, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def meta_from_frontmatter(fm: dict) -> Meta:
    return Meta(
        route=str(fm.get("route") or "unknown").strip() or "unknown",
        season=str(fm.get("season") or "unknown").strip() or "unknown",
        altitude=str(fm.get("altitude") or "unknown").strip() or "unknown",
        category=str(fm.get("category") or "unknown").strip() or "unknown",
        source_url=str(fm.get("source_url") or "").strip(),
        collected_at=str(fm.get("collected_at") or "").strip(),
        author_note=str(fm.get("author_note") or "").strip(),
        evidence_type=str(fm.get("evidence_type") or "unknown").strip() or "unknown",
        sample_size=_as_int(fm.get("sample_size"), 0),
        tags=list(fm.get("tags") or []),
    )


def _split_sections(lines: list[str], fallback_title: str) -> list[Section]:
    """按标题层级切 Section 树，代码块内的 # 不算标题。"""
    sections: list[Section] = []
    stack: list[tuple[int, str]] = []
    buf: list[str] = []
    current: Section | None = None
    in_fence = False

    def flush() -> None:
        nonlocal current
        if current is None:
            return
        current.content = "\n".join(buf).strip()
        if current.content:
            sections.append(current)
        buf.clear()

    for line in lines:
        if FENCE_RE.match(line):
            in_fence = not in_fence
            if current is None:
                current = Section(level=0, heading="", content="", path=fallback_title)
            buf.append(line)
            continue

        match = None if in_fence else HEADING_RE.match(line)
        if match:
            flush()
            level = len(match.group(1))
            heading = match.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, heading))
            current = Section(level=level, heading=heading, content="",
                              path="/".join(h for _, h in stack))
        else:
            if current is None:
                current = Section(level=0, heading="", content="", path=fallback_title)
            buf.append(line)

    flush()
    return sections


def _read_text(path: Path) -> str:
    for encoding in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    raise ParseError(f"无法按 utf-8 / gb18030 解码：{path}")


def parse_markdown(path: Path) -> Document:
    text = _read_text(path)
    fm: dict = {}
    m = FRONTMATTER_RE.match(text)
    body = text
    if m:
        fm = parse_frontmatter(m.group(1))
        body = text[m.end():]

    title = str(fm.get("title") or "").strip()
    if not title:
        first = HEADING_RE.match(body.lstrip())
        title = first.group(2).strip() if first else path.stem

    sections = _split_sections(body.splitlines(), title)
    if not sections:
        raise ParseError(f"未解析出任何正文：{path.name}")

    return Document(id=path.stem, title=title, sections=sections,
                    meta=meta_from_frontmatter(fm))


def parse_text(path: Path) -> Document:
    text = _read_text(path)
    if not text.strip():
        raise ParseError(f"空文件：{path.name}")
    return Document(id=path.stem, title=path.stem,
                    sections=[Section(level=0, heading="", content=text.strip(),
                                      path=path.stem)])


def extract_pdf_tables(path: Path) -> list[list[list[str]]]:
    """单独抽表格，返回每页的表格列表；表格不进正文，避免污染语义检索。"""
    import pdfplumber

    tables: list[list[list[str]]] = []
    with pdfplumber.open(str(path)) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables() or []:
                cleaned = [[(cell or "").strip() for cell in row] for row in table]
                if any(any(cell for cell in row) for row in cleaned):
                    tables.append(cleaned)
    return tables


def parse_pdf(path: Path) -> Document:
    """PDF 正文按页解析成 Section；扫描件（无文本层）直接判失败。"""
    import pdfplumber

    sections: list[Section] = []
    title = path.stem
    with pdfplumber.open(str(path)) as pdf:
        for index, page in enumerate(pdf.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                sections.append(Section(level=1, heading=f"p{index}", content=text,
                                        path=f"{title}/p{index}"))
    if not sections:
        raise ParseError(f"PDF 无文本层（疑似扫描件）：{path.name}")
    return Document(id=path.stem, title=title, sections=sections)


PARSERS = {".md": parse_markdown, ".markdown": parse_markdown,
           ".txt": parse_text, ".pdf": parse_pdf}


def parse(path: str | Path) -> Document:
    p = Path(path)
    parser = PARSERS.get(p.suffix.lower())
    if parser is None:
        raise ParseError(f"不支持的文件类型：{p.suffix}")
    if not p.exists():
        raise ParseError(f"文件不存在：{p}")
    try:
        return parser(p)
    except ParseError:
        raise
    except Exception as exc:  # noqa: BLE001 - 统一包装成 ParseError
        raise ParseError(f"{p.name}: {type(exc).__name__}: {exc}") from exc
