"""解析入口：遍历 data/raw，产出 Document 并落盘到 data/processed/documents.json。

用法：
    python -m src.ingest.run
输出：docs=?, success=?, failed=?, sections_avg=?
"""

from __future__ import annotations

import csv
import json
from dataclasses import asdict
from pathlib import Path

from src.config import cfg
from src.ingest import metadata
from src.ingest import iter_corpus_files
from src.ingest.cleaner import clean_document
from src.ingest.parser import ParseError, parse


def iter_raw_files(root: Path) -> list[Path]:
    return iter_corpus_files(root)


def run() -> dict:
    raw_dir = cfg.raw_dir
    out_dir = cfg.processed_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    files = iter_raw_files(raw_dir)
    docs, failures = [], []

    for path in files:
        try:
            doc = parse(path)
            doc.meta = metadata.extract("\n".join(s.content for s in doc.sections), doc.meta)
            clean_document(doc)
            docs.append(doc)
        except ParseError as exc:
            failures.append({"file": str(path.relative_to(raw_dir)), "reason": str(exc)})

    payload = [asdict(d) for d in docs]
    (out_dir / "documents.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    if failures:
        with (out_dir / "parse_failures.csv").open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=["file", "reason"])
            writer.writeheader()
            writer.writerows(failures)

    sections = [len(d.sections) for d in docs]
    stats = {
        "docs": len(files),
        "success": len(docs),
        "failed": len(failures),
        "sections_avg": round(sum(sections) / len(sections), 1) if sections else 0.0,
    }
    return stats


if __name__ == "__main__":
    s = run()
    print(f"docs={s['docs']}, success={s['success']}, failed={s['failed']}, "
          f"sections_avg={s['sections_avg']}")
