"""检索调优参数：从 .env 读取，不改变 Agent 工具签名。"""

import math
import os
from dataclasses import dataclass

from core import config  # noqa: F401 -- 加载仓库根 .env
from server.retrieval.types import RetrievalError


@dataclass(frozen=True)
class RetrievalSettings:
    mode: str = "hybrid"
    candidate_k: int = 30
    rrf_k: int = 60
    rerank_mode: str = "auto"
    rerank_model: str = "BAAI/bge-reranker-v2-m3"
    rerank_base_url: str = "https://api.siliconflow.cn/v1"
    rerank_timeout: float = 20
    local_path: str = "BAAI/bge-reranker-v2-m3"
    local_device: str = "auto"
    local_batch_size: int = 4
    local_max_length: int = 1024

    @classmethod
    def from_env(cls):
        try:
            result = cls(
                mode=os.getenv("RAG_RETRIEVAL_MODE", "hybrid"),
                candidate_k=int(os.getenv("RAG_CANDIDATE_K", "30")),
                rrf_k=int(os.getenv("RAG_RRF_K", "60")),
                rerank_mode=os.getenv("RAG_RERANK_MODE", "auto"),
                rerank_model=os.getenv("RAG_RERANK_MODEL", "BAAI/bge-reranker-v2-m3"),
                rerank_base_url=os.getenv("RAG_RERANK_BASE_URL", "https://api.siliconflow.cn/v1"),
                rerank_timeout=float(os.getenv("RAG_RERANK_TIMEOUT", "20")),
                local_path=os.getenv("BGE_RERANKER_LOCAL_PATH", "BAAI/bge-reranker-v2-m3"),
                local_device=os.getenv("BGE_RERANKER_LOCAL_DEVICE", "auto"),
                local_batch_size=int(os.getenv("BGE_RERANKER_LOCAL_BATCH_SIZE", "4")),
                local_max_length=int(os.getenv("BGE_RERANKER_MAX_LENGTH", "1024")),
            )
            if (result.mode not in {"dense", "hybrid"}
                    or result.rerank_mode not in {"auto", "api", "local", "none"}
                    or not 1 <= result.candidate_k <= 200 or not 1 <= result.rrf_k <= 1000
                    or not math.isfinite(result.rerank_timeout)
                    or not 0 < result.rerank_timeout <= 120
                    or not result.rerank_model.strip()
                    or not result.local_path.strip() or not result.local_device.strip()
                    or not 1 <= result.local_batch_size <= 64
                    or not 32 <= result.local_max_length <= 8192
                    or not result.rerank_base_url.startswith(("https://", "http://"))):
                raise ValueError
            return result
        except (ValueError, TypeError) as exc:
            raise RetrievalError("invalid_config", "RAG 环境变量配置无效") from exc

    def public_config(self):
        # 不记录 key、URL（可能带凭据）或本机路径。
        return {**{k: getattr(self, k) for k in (
            "mode", "candidate_k", "rrf_k", "rerank_mode", "rerank_model", "rerank_timeout",
            "local_device", "local_batch_size", "local_max_length"
        )}, "rerank_backend": self.backend()}

    def backend(self):
        if self.rerank_mode == "auto":
            return "api" if os.getenv("SILICONFLOW_API_KEY", "").strip() else "local"
        return self.rerank_mode
