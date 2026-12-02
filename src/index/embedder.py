"""向量化：全项目唯一的编码入口。

- 文档块：直接编码（BGE 系列不需要给文档加指令）
- 查询：加官方检索指令前缀，否则召回明显掉分
- 设备：默认 CPU（4GB 显存跑不动 fp32 大模型，且本项目语料规模小）
"""

from __future__ import annotations

import os

import numpy as np

from src.config import cfg

# BGE zh / m3 系列的官方查询指令
QUERY_PREFIX = "为这个句子生成表示以用于检索相关文章："


class Embedder:
    def __init__(self, model_name: str | None = None, device: str | None = None,
                 batch_size: int | None = None):
        self.model_name = model_name or cfg.embed_model
        self.device = device or cfg.embed_device
        if self.device == "auto":
            self.device = "cpu"
        self.batch_size = batch_size or cfg.embed_batch
        self._model = None

    @property
    def model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            cache = cfg.data_dir / "models"
            cache.mkdir(parents=True, exist_ok=True)
            # 优先用 scripts/fetch_model.py 落到本地的模型目录，避免每次联网
            local = cache / self.model_name.split("/")[-1]
            source = str(local) if local.exists() else self.model_name
            if not local.exists():
                os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
            self._model = SentenceTransformer(source, device=self.device,
                                              cache_folder=str(cache))
        return self._model

    def _encode(self, texts: list[str], show: bool) -> np.ndarray:
        vecs = self.model.encode(
            texts,
            batch_size=self.batch_size,
            normalize_embeddings=True,      # 余弦相似度直接点积
            convert_to_numpy=True,
            show_progress_bar=show,
        ).astype("float32")
        if vecs.shape[1] != cfg.embed_dim:
            raise ValueError(f"向量维度 {vecs.shape[1]} 与 init.sql 的 VECTOR({cfg.embed_dim}) 不一致")
        return vecs

    def encode_documents(self, texts: list[str], show_progress: bool = True) -> np.ndarray:
        return self._encode(texts, show_progress)

    def encode_query(self, query: str) -> np.ndarray:
        return self._encode([QUERY_PREFIX + query], False)[0]
