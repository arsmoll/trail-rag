"""建索引：parents / chunks / gear_specs 入库 + BM25 落盘。

幂等：每次先清空再重建，索引版本号写进 data/processed/index_meta.json，
消融实验要求"索引定版"，所以这里必须能稳定复现同一份索引。

用法：
    python -m src.index.build_index
"""

from __future__ import annotations

import csv
import json
import pickle
from pathlib import Path

import jieba
import psycopg
from rank_bm25 import BM25Okapi

from src.config import cfg
from src.index.embedder import Embedder


def _load_chunks() -> tuple[list[dict], list[dict]]:
    path = cfg.processed_dir / "chunks.json"
    if not path.exists():
        raise FileNotFoundError("先跑 python -m src.index.chunker")
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["parents"], data["children"]


def _rebuild_tables(conn, parents: list[dict], children: list[dict], vecs) -> dict[int, int]:
    """清空 → 写父块 → 写子块。返回 local_id → 数据库 id 的映射。"""
    pid_map: dict[int, int] = {}
    with conn.cursor() as cur:
        cur.execute("TRUNCATE chunks, parents RESTART IDENTITY CASCADE")
        for p in parents:
            cur.execute(
                "INSERT INTO parents (doc_id, section_path, content, token_count, meta) "
                "VALUES (%s,%s,%s,%s,%s) RETURNING id",
                (p["doc_id"], p["section_path"], p["content"], p["token_count"],
                 json.dumps(p["meta"], ensure_ascii=False)),
            )
            pid_map[p["local_id"]] = cur.fetchone()[0]

        rows = []
        for c, v in zip(children, vecs):
            meta = dict(c["meta"])
            meta["section_path"] = c["section_path"]
            meta["embed_text"] = c.get("embed_text") or c["content"]
            rows.append((pid_map[c["parent_local_id"]], c["doc_id"], c["content"],
                         c["token_count"], v.tolist(), json.dumps(meta, ensure_ascii=False)))
        cur.executemany(
            "INSERT INTO chunks (parent_id, doc_id, content, token_count, embedding, meta) "
            "VALUES (%s,%s,%s,%s,%s,%s)", rows,
        )
    return pid_map


def _build_bm25(children: list[dict], chunk_db_ids: list[int]) -> dict:
    toks = [list(jieba.cut(c.get("embed_text") or c["content"])) for c in children]
    bm25 = BM25Okapi(toks)
    return {"chunk_ids": chunk_db_ids, "tokens": toks, "model": bm25}


def _load_gear_specs(conn) -> int:
    path = cfg.structured_dir / "gear_specs.csv"
    if not path.exists():
        return 0
    with path.open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return 0
    with conn.cursor() as cur:
        # 兼容老库：只加列，不改已有数据；新库由 scripts/init.sql 建好。
        cur.execute("ALTER TABLE gear_specs ADD COLUMN IF NOT EXISTS test_standard TEXT")
        cur.execute("ALTER TABLE gear_specs ADD COLUMN IF NOT EXISTS evidence_type TEXT")
        cur.execute("ALTER TABLE gear_specs ADD COLUMN IF NOT EXISTS fill_weight_g INT")
        cur.execute("ALTER TABLE gear_specs ADD COLUMN IF NOT EXISTS r_value NUMERIC(3,1)")
        cur.execute("ALTER TABLE gear_specs ADD COLUMN IF NOT EXISTS fill_power INT")
        cur.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS gear_specs_uniq ON gear_specs"
            " (brand, model, category, COALESCE(test_standard, ''))"
        )
        cur.execute("TRUNCATE gear_specs RESTART IDENTITY")
        numeric_cols = ("weight_g", "fill_weight_g", "waterproof_mm", "breathability_g",
                        "comfort_temp_c", "limit_temp_c", "capacity_l", "r_value",
                        "fill_power")
        for r in rows:
            # CSV 少写一个逗号会让后续列整体左移，报成"无法转换"却很难定位。
            # 这里先逐列校验，把出错的型号与列名直接抛出来。
            for col in numeric_cols:
                v = (r.get(col) or "").strip()
                if v:
                    try:
                        float(v)
                    except ValueError:
                        raise ValueError(
                            f"gear_specs.csv 数值列异常：model={r.get('model')!r} "
                            f"column={col} value={v!r}（多为该行列数与表头不一致）"
                        ) from None
            cur.execute(
                "INSERT INTO gear_specs (category, brand, model, weight_g, waterproof_mm,"
                " breathability_g, comfort_temp_c, limit_temp_c, capacity_l, source_url,"
                " updated_at, test_standard, evidence_type, fill_weight_g, r_value, fill_power)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                (r["category"], r["brand"], r["model"], int(float(r["weight_g"] or 0)) or None,
                 int(float(r["waterproof_mm"] or 0)) or None,
                 int(float(r["breathability_g"] or 0)) or None,
                 float(r["comfort_temp_c"]) if r["comfort_temp_c"] else None,
                 float(r["limit_temp_c"]) if r["limit_temp_c"] else None,
                 float(r["capacity_l"]) if r["capacity_l"] else None,
                 r["source_url"], r["updated_at"],
                 r.get("test_standard") or None, r.get("evidence_type") or None,
                 int(float(r.get("fill_weight_g") or 0)) or None,
                 float(r["r_value"]) if r.get("r_value") else None,
                 int(float(r["fill_power"])) if r.get("fill_power") else None),
            )
    return len(rows)


def build() -> dict:
    parents, children = _load_chunks()
    embedder = Embedder()
    texts = [c.get("embed_text") or c["content"] for c in children]
    print(f"[embed] {embedder.model_name} on {embedder.device}，{len(texts)} 个子块…")
    vecs = embedder.encode_documents(texts)

    with psycopg.connect(cfg.pg_dsn) as conn:
        _rebuild_tables(conn, parents, children, vecs)
        gear_n = _load_gear_specs(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM chunks ORDER BY id")
            chunk_ids = [r[0] for r in cur.fetchall()]

    bm25 = _build_bm25(children, chunk_ids)
    with (cfg.processed_dir / "bm25.pkl").open("wb") as f:
        pickle.dump(bm25, f)

    meta = {"model": embedder.model_name, "device": embedder.device, "dim": cfg.embed_dim,
            "parents": len(parents), "children": len(children), "gear_specs": gear_n}
    (cfg.processed_dir / "index_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def smoke_query(q: str = "格聂 睡袋 温标") -> list[tuple[str, float]]:
    """建完索引立刻验证一次向量检索，防止"建成功但检索是坏的"。"""
    embedder = Embedder()
    qvec = embedder.encode_query(q).tolist()
    with psycopg.connect(cfg.pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT doc_id, left(content, 60), 1 - (embedding <=> %s::vector) AS score "
            "FROM chunks ORDER BY embedding <=> %s::vector LIMIT 3",
            (qvec, qvec),
        )
        return [(f"{d} | {c}", round(float(s), 4)) for d, c, s in cur.fetchall()]


if __name__ == "__main__":
    meta = build()
    print("，".join(f"{k}={v}" for k, v in meta.items()))
