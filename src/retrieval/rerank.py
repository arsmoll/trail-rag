"""重排执行器：把"怎么调 CrossEncoder"集中到一处。

三个实测出来的性能事实（本机 i5-10200H / 8GB RAM，CPU 推理）：
1. 长文本是主要成本：20 对 512 token 的父块 34.4s，同样 20 对子块 6.9s。
   → 检索阶段只喂 embed_text（带标题的短块），父块只在引用校验兜底时才打分。
2. 按长度排序再分批，能显著减少 padding 浪费（长度方差大的时候尤其明显）。
3. 显式 inference_mode + 固定 batch，避免每次调用重新建计算图、也避免线程争抢。
"""

from __future__ import annotations

import os

import torch


def setup_threads() -> int:
    """CPU 推理的线程数要显式定死：默认按逻辑核（8）开会互相抢核，
    实测同一批重排从 12.7s 降到 6-7s。"""
    n = int(os.getenv("TORCH_THREADS", "4"))
    if torch.get_num_threads() != n:
        torch.set_num_threads(n)
    return n


class Reranker:
    def __init__(self, model_path: str, device: str = "cpu",
                 max_length: int = 512, batch_size: int = 16):
        from sentence_transformers import CrossEncoder

        setup_threads()
        self.batch_size = batch_size
        self.model = CrossEncoder(model_path, device=device, max_length=max_length)

    def predict(self, pairs: list[tuple[str, str]], batch_size: int | None = None) -> list[float]:
        if not pairs:
            return []
        b = batch_size or self.batch_size
        # 用字符数当长度代理（中文 1 字≈1 token），只用于排序，不追求精确
        lens = [len(t) for _, t in pairs]
        order = sorted(range(len(pairs)), key=lambda i: lens[i])
        out = [0.0] * len(pairs)
        with torch.inference_mode():
            for start in range(0, len(order), b):
                idx = order[start:start + b]
                scores = self.model.predict([pairs[i] for i in idx],
                                            batch_size=len(idx), show_progress_bar=False)
                for i, s in zip(idx, scores):
                    out[i] = float(s)
        return out

    # 兼容 CrossEncoder 的常用接口
    def __call__(self, pairs, **kw):
        return self.predict(pairs, **kw)
