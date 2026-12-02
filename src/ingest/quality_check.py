"""语料质检：只输出报告，绝不修改原文件（04 文档 Step 1.4）。

用法：
    python -m src.ingest.quality_check
产出：
    data/processed/quality_report.csv  (file, check_item, severity, detail)
"""

from __future__ import annotations

import csv
import re
from collections import defaultdict
from pathlib import Path

from src.config import cfg
from src.ingest import iter_corpus_files
from src.ingest.parser import ParseError, parse, parse_frontmatter, FRONTMATTER_RE

REQUIRED = ("title", "route", "season", "category", "source_url", "collected_at",
            "evidence_type", "tags")
AD_WORDS = ("点击购买", "扫码", "限时", "爆款", "必打卡", "保姆级", "绝美", "领券", "下单")
UNIT_RULES = {
    "weight": re.compile(r"\d+(\.\d+)?\s*(盎司|oz|磅|lb)\b", re.I),
    "waterproof": re.compile(r"\d+\s*米\s*(防水|防水指数)"),
    "temp": re.compile(r"\d+\s*(℉|华氏)"),
}


def _frontmatter_of(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="ignore")
    m = FRONTMATTER_RE.match(text)
    return parse_frontmatter(m.group(1)) if m else {}


def _similar(a: str, b: str) -> float:
    from difflib import SequenceMatcher
    return SequenceMatcher(None, a, b).ratio()


def run() -> dict:
    raw_dir = cfg.raw_dir
    out_csv = cfg.processed_dir / "quality_report.csv"
    cfg.processed_dir.mkdir(parents=True, exist_ok=True)

    files = iter_corpus_files(raw_dir)
    rows: list[dict] = []
    per_route: dict[str, list[tuple[str, str]]] = defaultdict(list)
    route_risk = defaultdict(int)

    for path in files:
        rel = str(path.relative_to(raw_dir))
        fm = _frontmatter_of(path)
        for key in REQUIRED:
            if key not in fm or fm.get(key) in ("", [], None):
                rows.append({"file": rel, "check_item": f"missing:{key}",
                             "severity": "high", "detail": "必填字段缺失"})

        try:
            doc = parse(path)
            text = "\n".join(s.content for s in doc.sections)
        except ParseError as exc:
            rows.append({"file": rel, "check_item": "parse_failed",
                         "severity": "high", "detail": str(exc)[:120]})
            continue

        for unit, pattern in UNIT_RULES.items():
            hit = pattern.search(text)
            if hit:
                rows.append({"file": rel, "check_item": f"unit_mix:{unit}",
                             "severity": "medium", "detail": hit.group(0)})

        for line in text.splitlines():
            if any(w in line for w in AD_WORDS):
                rows.append({"file": rel, "check_item": "ad_line",
                             "severity": "medium", "detail": line.strip()[:80]})

        route = str(fm.get("route") or "unknown")
        per_route[route].append((rel, text[:4000]))
        if str(fm.get("category") or "") == "risk":
            route_risk[route] += 1

    for route, items in per_route.items():
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                score = _similar(items[i][1], items[j][1])
                if score > 0.9:
                    rows.append({"file": items[j][0], "check_item": "duplicate",
                                 "severity": "high",
                                 "detail": f"与 {items[i][0]} 相似度 {score:.2f}"})

    for route in per_route:
        if route_risk[route] < 1:
            rows.append({"file": f"{route}/", "check_item": "missing_risk_doc",
                         "severity": "high", "detail": "该路线至少需要 1 篇 risk 复盘"})

    with out_csv.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["file", "check_item", "severity", "detail"])
        writer.writeheader()
        writer.writerows(rows)

    missing = sum(1 for r in rows if r["check_item"].startswith("missing:"))
    dup = sum(1 for r in rows if r["check_item"] == "duplicate")
    return {"docs": len(files), "issues": len(rows), "missing_fields": missing,
            "dup": dup, "report": str(out_csv.relative_to(cfg.data_dir.parent))}


if __name__ == "__main__":
    s = run()
    print(f"docs={s['docs']}, params=待统计, missing_fields={s['missing_fields']}, "
          f"dup={s['dup']}, issues={s['issues']}")
    print(f"report -> {s['report']}")
