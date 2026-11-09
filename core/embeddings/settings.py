"""Embedding 配置；沿用 core.config 从根目录加载的 .env。"""

import os
from dataclasses import dataclass

from core import config  # noqa: F401 -- 统一加载仓库根 .env


class EmbeddingError(RuntimeError):
    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable


@dataclass(frozen=True)
class EmbeddingSettings:
    api_key: str
    base_url: str
    api_model: str
    timeout: float
    api_batch_size: int
    local_path: str
    local_device: str
    local_batch_size: int

    @classmethod
    def from_env(cls):
        try:
            result = cls(
                api_key=os.getenv("SILICONFLOW_API_KEY", ""),
                base_url=os.getenv("EMBEDDING_API_BASE_URL", "https://api.siliconflow.cn/v1"),
                api_model=os.getenv("EMBEDDING_API_MODEL", "BAAI/bge-m3"),
                timeout=float(os.getenv("EMBEDDING_API_TIMEOUT", "10")),
                api_batch_size=int(os.getenv("EMBEDDING_API_BATCH_SIZE", "32")),
                local_path=os.getenv("BGE_M3_LOCAL_PATH", "BAAI/bge-m3"),
                local_device=os.getenv("BGE_M3_LOCAL_DEVICE", "auto"),
                local_batch_size=int(os.getenv("BGE_M3_LOCAL_BATCH_SIZE", "4")),
            )
            if (not 0 < result.timeout <= 120 or not 1 <= result.api_batch_size <= 64
                    or not 1 <= result.local_batch_size <= 64 or not result.local_path.strip()
                    or result.api_model not in {"BAAI/bge-m3", "Pro/BAAI/bge-m3"}):
                raise ValueError
            return result
        except ValueError as exc:
            raise EmbeddingError("invalid_config", "Embedding 环境变量配置无效") from exc
