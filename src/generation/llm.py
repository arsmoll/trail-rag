"""OpenAI 兼容的 LLM 客户端。temperature 固定取 config（消融要求温度为 0）。"""

from __future__ import annotations

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from src.config import Cfg, cfg as default_cfg


class LLMError(RuntimeError):
    pass


class OpenAICompatLLM:
    def __init__(self, cfg: Cfg | None = None):
        self.cfg = cfg or default_cfg
        if not self.cfg.llm_api_key or self.cfg.llm_api_key.startswith("sk-replace"):
            raise LLMError("LLM_API_KEY 未配置：请在 .env 里填入真实 key")
        self.url = self.cfg.llm_api_base.rstrip("/") + "/chat/completions"
        self.last_usage: dict = {}

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    def _post(self, payload: dict) -> dict:
        headers = {"Authorization": f"Bearer {self.cfg.llm_api_key}",
                   "Content-Type": "application/json"}
        with httpx.Client(timeout=self.cfg.llm_timeout_s) as client:
            r = client.post(self.url, json=payload, headers=headers)
            if r.status_code >= 400:
                raise LLMError(f"LLM {r.status_code}: {r.text[:200]}")
            return r.json()

    def chat(self, messages: list[dict]) -> str:
        payload = {
            "model": self.cfg.llm_model,
            "messages": messages,
            "temperature": self.cfg.llm_temperature,
            "max_tokens": self.cfg.llm_max_tokens,
        }
        data = self._post(payload)
        # 评测要报平均 token，这里记下原始 usage（含 prompt/completion 拆分）
        self.last_usage = data.get("usage") or {}
        try:
            return data["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"LLM 返回结构异常：{data}") from e
