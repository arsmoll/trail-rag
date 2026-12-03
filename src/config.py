"""全项目唯一配置入口。

所有阈值、模型名、开关只在这里读一次：
- 扫阈值（05 文档）改 .env 里一个值即可
- 跑消融（C0–C4）用 with_preset()，不改代码
- 任何模块都不许自己硬编码参数
"""

from __future__ import annotations

from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Cfg(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = "dev"

    # ---------- 模型 ----------
    llm_mode: str = "api"          # api | local
    llm_api_base: str = ""
    llm_api_key: str = ""
    llm_model: str = "qwen2.5-7b-instruct"
    llm_temperature: float = 0.0
    llm_max_tokens: int = 512
    llm_timeout_s: int = 60

    embed_model: str = "BAAI/bge-m3"
    embed_device: str = "auto"     # cuda | cpu | auto（4GB 显存建议 cpu）
    embed_batch: int = 32
    embed_dim: int = 1024          # 必须与 init.sql 的 VECTOR(1024) 一致

    rerank_model: str = "BAAI/bge-reranker-v2-m3"
    rerank_device: str = "auto"
    # 重排候选池：本机重排 1 对约 0.55–0.73s（bge-reranker-v2-m3，CPU 4 线程），池子大小几乎线性决定检索耗时。
    # 33 题分层实测（scripts/bench_retrieval.py，results/bench_pool_small.json）：
    #   pool12 recall 0.9697 / MRR 0.8864 / 10.6s，pool8 0.9697 / 0.9192 / 6.4s，
    #   pool6 0.9697 / 0.9192 / 5.1s，pool4 1.0 / 0.9318 / 4.0s。
    # 池子越小反而越准，是因为 RRF 已把 gold 排进前列，多喂候选只是给重排器更多"降权正确文档"的机会。
    # 取 8 而不是 4/6：要给 top5 留替换余量，且 multi_hop 需要两篇不同文档同时在池内。
    rerank_pool: int = 8
    rerank_max_length: int = 512
    rerank_batch: int = 16

    # ---------- 存储 ----------
    pg_dsn: str = "postgresql://trail:trail@localhost:5433/trail"
    redis_url: str = "redis://localhost:6380/0"
    cache_enabled: bool = True
    cache_sim: float = 0.92
    cache_ttl_s: int = 86400

    # ---------- 切分 ----------
    chunk_parent_size: int = 1000
    chunk_child_size: int = 250
    chunk_overlap: int = 50
    use_parent_child: bool = True
    # 这两类章节是给语料做锚点和溯源用的，不是答案来源：
    # 实测它们会把"常见问法"里的问句原样召回，重排分甚至高过正文，必须排除建索引。
    index_exclude_sections: tuple[str, ...] = ("常见问法", "可信度说明")

    # ---------- 检索 ----------
    top_k_vec: int = 20
    top_k_bm25: int = 20
    rrf_k: int = 60
    rerank_top_n: int = 5
    # 重排候选池：本机重排 1 对约 0.55–0.73s（bge-reranker-v2-m3，CPU 4 线程），池子大小几乎线性决定检索耗时。
    # 33 题分层实测（scripts/bench_retrieval.py，results/bench_pool_small.json）：
    #   pool12 recall 0.9697 / MRR 0.8864 / 10.6s，pool8 0.9697 / 0.9192 / 6.4s，
    #   pool6 0.9697 / 0.9192 / 5.1s，pool4 1.0 / 0.9318 / 4.0s。
    # 池子越小反而越准，是因为 RRF 已把 gold 排进前列，多喂候选只是给重排器更多"降权正确文档"的机会。
    # 取 8 而不是 4/6：要给 top5 留替换余量，且 multi_hop 需要两篇不同文档同时在池内。
    rerank_pool: int = 8
    use_bm25: bool = True
    use_rerank: bool = True

    # ---------- 生成与安全 ----------
    use_verify: bool = True
    use_guard: bool = True
    # 参数类问题优先走 gear_specs 结构化路由（模板 SQL + 字段白名单）。
    # 只有命中才直接作答；未命中一律回主链，由检索闸门决定拒答，绝不编型号。
    use_spec_router: bool = True
    # 多轮问题先改写，再与原问双路检索；失败时只使用原问。
    use_query_rewrite: bool = True
    # 0.40 而不是 0.35：E076「推荐几部好看的电影」实测向量分在 0.349–0.351 之间漂
    # （同一问题不同轮次能差 0.002，正好跨过 0.35），而它的重排分 0.264 高于 0.08，
    # 两道线全过就会放行编造。抬到 0.40 后余量 0.05；本批正例最低是 E047 的 0.413，仍在线上。
    # 注意 .env 里也有 REFUSE_THRESHOLD，pydantic 以 .env 为准，两边必须同步改。
    refuse_threshold: float = 0.40
    # 重排分闸门：域外题的向量分未必低（"四姑娘山二峰冬季装备" vec 0.490），
    # 但最相关那篇的重排分只有 0.053，能拦住。两个闸门取"或"。
    # 定 0.08 的理由：跨路线比较题的 top 重排分天然只有 0.03–0.27，0.30 会误拒 11/24 条
    # multi_hop；0.08 既保住越界题（E076 电影 vec 0.349 被向量线拦、E086 被重排线拦），
    # 又把误拒压到 2 条。扫描证据见 results/threshold_scan.json 与 _predict_guard2 结论。
    rerank_threshold: float = 0.08
    citation_pass: float = 0.6
    citation_weak: float = 0.4
    citation_fail_ratio: float = 0.2
    guard_fail_ratio: float = 0.5

    # ---------- 派生路径 ----------
    @property
    def data_dir(self) -> Path:
        return BASE_DIR / "data"

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def processed_dir(self) -> Path:
        return self.data_dir / "processed"

    @property
    def structured_dir(self) -> Path:
        return self.data_dir / "structured"

    @property
    def eval_dir(self) -> Path:
        return self.data_dir / "eval"

    @model_validator(mode="after")
    def _check_ranges(self) -> "Cfg":
        if self.chunk_child_size >= self.chunk_parent_size:
            raise ValueError("chunk_child_size 必须小于 chunk_parent_size")
        if self.chunk_overlap >= self.chunk_child_size:
            raise ValueError("chunk_overlap 必须小于 chunk_child_size")
        if self.citation_weak >= self.citation_pass:
            raise ValueError("citation_weak 必须小于 citation_pass")
        if self.rerank_top_n > self.top_k_vec:
            raise ValueError("rerank_top_n 不能大于 top_k_vec")
        if self.rerank_pool < self.rerank_top_n:
            raise ValueError("rerank_pool 不能小于 rerank_top_n（否则取不满 top-n）")
        if not 0.0 < self.cache_sim <= 1.0:
            raise ValueError("cache_sim 必须在 (0, 1] 内")
        return self

    def with_preset(self, name: str) -> "Cfg":
        """返回应用了消融档位的新配置，不修改全局 cfg。"""
        if name not in ABLATION:
            raise KeyError(f"未知配置档位：{name}，可选 {list(ABLATION)}")
        return self.model_copy(update=ABLATION[name])


# 05 文档 4.1 的五档 + 两个拆分档。
# C4v / C4g 是为了修掉"C4 同时开校验与拒答、两变量同改"的问题：
# 报告里可以按 C3 → C4v → C4g → C4 四行给更干净的归因。
ABLATION: dict[str, dict[str, bool]] = {
    "C0": {"use_parent_child": False, "use_bm25": False, "use_rerank": False,
           "use_verify": False, "use_guard": False},
    "C1": {"use_parent_child": True, "use_bm25": False, "use_rerank": False,
           "use_verify": False, "use_guard": False},
    "C2": {"use_parent_child": True, "use_bm25": True, "use_rerank": False,
           "use_verify": False, "use_guard": False},
    "C3": {"use_parent_child": True, "use_bm25": True, "use_rerank": True,
           "use_verify": False, "use_guard": False},
    "C4v": {"use_parent_child": True, "use_bm25": True, "use_rerank": True,
            "use_verify": True, "use_guard": False},
    "C4g": {"use_parent_child": True, "use_bm25": True, "use_rerank": True,
            "use_verify": False, "use_guard": True},
    "C4": {"use_parent_child": True, "use_bm25": True, "use_rerank": True,
           "use_verify": True, "use_guard": True},
}


cfg = Cfg()
