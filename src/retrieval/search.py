"""混合检索：向量 + BM25 → RRF 融合 → 重排 → 父块扩展。

设计要点（与 01/02/04 对齐）：
- 四路分数全部保留在 Hit 里，归因和消融报告靠它
- 元数据过滤：route / category 走 SQL（能走索引），season 走区间匹配（数学上无法用等值）
- use_parent_child=False 时父块文本退化为子块文本，用来跑 C0 基线
"""

from __future__ import annotations

import pickle
import time
from dataclasses import replace

import jieba
import psycopg
from rank_bm25 import BM25Okapi

from src.config import Cfg, cfg as default_cfg
from src.index.embedder import Embedder
from src.ingest.metadata import season_covers
from src.models import Hit

_COLS = "c.id, c.parent_id, c.doc_id, c.content, c.meta, p.content"


class Retriever:
    def __init__(self, cfg: Cfg | None = None, embedder: Embedder | None = None):
        self.cfg = cfg or default_cfg
        self.embedder = embedder or Embedder()
        self._bm25 = None
        self._reranker = None

    # ---------- 索引侧 ----------
    @property
    def bm25(self) -> dict:
        if self._bm25 is None:
            path = self.cfg.processed_dir / "bm25.pkl"
            if not path.exists():
                raise FileNotFoundError("先跑 python -m src.index.build_index")
            with path.open("rb") as f:
                self._bm25 = pickle.load(f)
        return self._bm25

    @property
    def reranker(self):
        if self._reranker is None:
            from src.retrieval.rerank import Reranker

            local = self.cfg.data_dir / "models" / self.cfg.rerank_model.split("/")[-1]
            source = str(local) if local.exists() else self.cfg.rerank_model
            device = "cpu" if self.cfg.rerank_device == "auto" else self.cfg.rerank_device
            self._reranker = Reranker(source, device=device,
                                      max_length=self.cfg.rerank_max_length,
                                      batch_size=self.cfg.rerank_batch)
        return self._reranker

    # ---------- 过滤 ----------
    @staticmethod
    def _where(flt: dict | None) -> tuple[str, list]:
        if not flt:
            return "", []
        clauses, params = [], []
        if flt.get("route") and flt["route"] != "unknown":
            clauses.append("c.meta->>'route' = %s")
            params.append(flt["route"])
        if flt.get("category") and flt["category"] != "unknown":
            clauses.append("c.meta->>'category' = %s")
            params.append(flt["category"])
        return (" WHERE " + " AND ".join(clauses)) if clauses else "", params

    def _season_ok(self, meta: dict, season: str | None) -> bool:
        return season_covers(meta.get("season", "unknown"), season)

    def _fetch_chunks(self, chunk_ids: list[int]) -> dict[int, dict]:
        if not chunk_ids:
            return {}
        with psycopg.connect(self.cfg.pg_dsn) as conn, conn.cursor() as cur:
            cur.execute(
                f"SELECT {_COLS} FROM chunks c JOIN parents p ON p.id = c.parent_id "
                "WHERE c.id = ANY(%s)", (chunk_ids,))
            return {r[0]: {"chunk_id": r[0], "parent_id": r[1], "doc_id": r[2],
                           "content": r[3], "meta": r[4], "parent_text": r[5]}
                    for r in cur.fetchall()}

    # ---------- 两路召回 ----------
    def vec_search(self, query: str, flt: dict | None = None, k: int | None = None) -> list[tuple[int, float]]:
        k = k or self.cfg.top_k_vec
        where, params = self._where(flt)
        qvec = self.embedder.encode_query(query).tolist()
        with psycopg.connect(self.cfg.pg_dsn) as conn, conn.cursor() as cur:
            cur.execute(
                f"SELECT c.id, 1 - (c.embedding <=> %s::vector) AS score FROM chunks c{where} "
                "ORDER BY c.embedding <=> %s::vector LIMIT %s",
                (qvec, *params, qvec, k * 3 if flt and flt.get("season") else k))
            rows = cur.fetchall()
        return [(i, float(s)) for i, s in rows]

    def bm25_search(self, query: str, flt: dict | None = None, k: int | None = None) -> list[tuple[int, float]]:
        k = k or self.cfg.top_k_bm25
        bm = self.bm25
        scores = bm["model"].get_scores(list(jieba.cut(query)))
        order = scores.argsort()[::-1]
        cand = [(bm["chunk_ids"][i], float(scores[i])) for i in order[: k * 3 if flt and flt.get("season") else k]]
        return [c for c in cand if c[1] > 0]

    # ---------- 融合与精排 ----------
    @staticmethod
    def rrf(vec: list[tuple[int, float]], bm: list[tuple[int, float]], k: int) -> list[tuple[int, float]]:
        score: dict[int, float] = {}
        for rank, (cid, _) in enumerate(vec, 1):
            score[cid] = score.get(cid, 0.0) + 1.0 / (k + rank)
        for rank, (cid, _) in enumerate(bm, 1):
            score[cid] = score.get(cid, 0.0) + 1.0 / (k + rank)
        return sorted(score.items(), key=lambda x: -x[1])

    # ---------- 预热 ----------
    def warmup(self) -> dict:
        """把模型加载与首次推理的成本从"第一个用户问题"挪到启动阶段。

        实测冷启动首题检索 90.3s、第二题起 6–8s：差的那 80 多秒全在
        加载 bge-m3 / reranker 与 cuDNN 之外的首批算子初始化，
        跑批时它会直接顶高 p95，线上则是第一个用户白等一分半。
        """
        t0 = time.time()
        t_embed = time.time()
        self.embedder.encode_query("预热")
        embed_ms = int((time.time() - t_embed) * 1000)
        t_rr = time.time()
        self.reranker.predict([("预热", "预热文本")])
        rerank_ms = int((time.time() - t_rr) * 1000)
        # BM25 是本地文件，顺手载入，避免首题多一次 IO
        _ = self.bm25
        return {"embed_ms": embed_ms, "rerank_ms": rerank_ms,
                "total_ms": int((time.time() - t0) * 1000)}

    def search(self, query: str, flt: dict | None = None,
               cfg: Cfg | None = None) -> tuple[list[Hit], float]:
        """返回 (命中列表, 闸门用的最高向量分)。"""
        cfg = cfg or self.cfg
        vec = self.vec_search(query, flt)
        top_vec_score = vec[0][1] if vec else 0.0
        bm = self.bm25_search(query, flt) if cfg.use_bm25 else []

        if cfg.use_bm25:
            fused = self.rrf(vec, bm, cfg.rrf_k)
            vec_map = dict(vec)
            bm_map = dict(bm)
        else:
            fused = vec
            vec_map, bm_map = dict(vec), {}

        # season 过滤：召回后再筛（过滤条件写不进向量相似度）
        rows = self._fetch_chunks([cid for cid, _ in fused])
        if not rows:
            return [], top_vec_score
        if flt and flt.get("season"):
            fused = [(cid, s) for cid, s in fused if self._season_ok(rows[cid]["meta"], flt["season"])]

        cand = fused[: cfg.rerank_pool] if cfg.use_rerank else fused[: cfg.rerank_top_n]
        if cfg.use_rerank and cand:
            # 重排用带出处的 embed_text：只喂裸片段会把相关度严重压低（实测 0.18 vs 0.999）
            pairs = [(query, rows[cid]["meta"].get("embed_text") or rows[cid]["content"])
                     for cid, _ in cand]
            rr_scores = self.reranker.predict(pairs)
            cand = sorted(((cid, float(s)) for (cid, _), s in zip(cand, rr_scores)), key=lambda x: -x[1])

        hits: list[Hit] = []
        for cid, rr in cand[: cfg.rerank_top_n]:
            r = rows[cid]
            use_parent = cfg.use_parent_child
            hits.append(Hit(
                chunk_id=cid, parent_id=r["parent_id"], doc_id=r["doc_id"],
                text=r["content"],
                parent_text=r["parent_text"] if use_parent else r["content"],
                vec_score=vec_map.get(cid, 0.0), bm25_score=bm_map.get(cid, 0.0),
                rrf_score=dict(fused).get(cid, 0.0), rerank_score=rr if cfg.use_rerank else 0.0,
                meta=r["meta"],
            ))
        return hits, top_vec_score


def guard(hits: list[Hit], top_score: float, cfg: Cfg | None = None) -> tuple[bool, str]:
    """检索阶段的硬闸门：向量分或重排分不过线就直接拒，不劳模型编。

    两道线各管一件事：向量分是"语料里有没有这个话题"，
    重排分是"最相关的那篇到底有多相关"。

    为什么重排线只要 0.08（而不是 0.30）：实测跨路线比较题（"三条线睡袋余量差在哪"）
    的 top 重排分天然只有 0.03–0.27——证据摊在几篇里，单篇自然不会高。原来一条 0.30
    把 24 条 multi_hop 误拒了 11 条。把重排线压到 0.08 后单靠"向量线 0.35 + 重排线 0.08"
    就能区分：越界题向量分 0.00–0.41 全被第一道线拦住（"推荐几部电影"0.349、
    四姑娘山 0.490 但重排 0.053 被第二道拦住），不必再为一个题型造特例分支。
    """
    cfg = cfg or default_cfg
    if not cfg.use_guard:
        return False, ""
    if not hits:
        return True, "无召回结果"
    if top_score < cfg.refuse_threshold:
        return True, f"向量分 {top_score:.3f} < {cfg.refuse_threshold}"
    if cfg.use_rerank and hits[0].rerank_score < cfg.rerank_threshold:
        return True, f"重排分 {hits[0].rerank_score:.3f} < {cfg.rerank_threshold}"
    return False, ""


def should_refuse(top_score: float, cfg: Cfg | None = None) -> bool:
    """兼容旧调用：只看向量分。"""
    cfg = cfg or default_cfg
    return cfg.use_guard and top_score < cfg.refuse_threshold


if __name__ == "__main__":
    import sys

    q = " ".join(sys.argv[1:]) or "格聂八月睡袋够不够"
    r = Retriever()
    hits, top = r.search(q)
    print(f"query={q} top_vec={top:.4f} hits={len(hits)}")
    for h in hits:
        print(f"  {h.doc_id:14s} vec={h.vec_score:.3f} bm25={h.bm25_score:.2f} "
              f"rrf={h.rrf_score:.4f} rerank={h.rerank_score:.3f} | {h.text[:40]}")
    refuse, why = guard(hits, top, r.cfg)
    print("拒答？", refuse, why)
