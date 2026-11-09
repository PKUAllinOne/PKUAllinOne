"""统一的 BGE-M3 dense embedding：硅基流动优先，失败后整批本地回退。"""

import logging
import math
from functools import lru_cache
from threading import Lock

from openai import APIError, APITimeoutError, OpenAI

from core.embeddings.settings import EmbeddingError, EmbeddingSettings

logger = logging.getLogger(__name__)
MODEL_NAME = "BAAI/bge-m3"
DIMENSION = 1024
_LOCAL_LOCK = Lock()


def _validate_vectors(vectors, count: int) -> list[list[float]]:
    if len(vectors) != count:
        raise EmbeddingError("invalid_response", "Embedding 返回数量不匹配")
    result = []
    for vector in vectors:
        if len(vector) != DIMENSION:
            raise EmbeddingError("invalid_response", "Embedding 维度必须为 1024")
        values = [float(v) for v in vector]
        norm = math.sqrt(sum(v * v for v in values))
        if not math.isfinite(norm) or norm == 0:
            raise EmbeddingError("invalid_response", "Embedding 包含非有限值或零向量")
        result.append([v / norm for v in values])
    return result


def _embed_api(texts: list[str], settings: EmbeddingSettings) -> list[list[float]]:
    if not settings.api_key:
        raise EmbeddingError("unavailable", "未配置硅基流动 key")
    vectors = []
    # 禁用 SDK 自动重试，避免本地回退前反复等待；客户端在调用结束时释放。
    with OpenAI(api_key=settings.api_key, base_url=settings.base_url,
                timeout=settings.timeout, max_retries=0) as client:
        for offset in range(0, len(texts), settings.api_batch_size):
            batch = texts[offset:offset + settings.api_batch_size]
            response = client.embeddings.create(model=settings.api_model, input=batch)
            ordered = sorted(response.data, key=lambda item: item.index)
            if [item.index for item in ordered] != list(range(len(batch))):
                raise EmbeddingError("invalid_response", "Embedding 返回索引不完整")
            vectors.extend(_validate_vectors([item.embedding for item in ordered], len(batch)))
    return vectors


@lru_cache(maxsize=1)
def _load_local_model(path: str, device: str):
    # 延迟导入；纯 API 和 fixtures 模式无需安装/加载本地模型依赖。
    import torch
    from sentence_transformers import SentenceTransformer

    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    model = SentenceTransformer(
        path, device=device, local_files_only=True, trust_remote_code=False,
        model_kwargs={"torch_dtype": torch.float16 if device.startswith("cuda") else torch.float32},
    )
    model.max_seq_length = 8192
    return model


def _embed_local(texts: list[str], settings: EmbeddingSettings) -> list[list[float]]:
    with _LOCAL_LOCK:
        model = _load_local_model(settings.local_path, settings.local_device)
        for offset in range(0, len(texts), settings.local_batch_size):
            batch = texts[offset:offset + settings.local_batch_size]
            tokens = model.tokenizer(batch, truncation=False)["input_ids"]
            if any(len(ids) > 8192 for ids in tokens):
                raise EmbeddingError("invalid_input", "文本超过 BGE-M3 的 8192 token 上限")
        vectors = model.encode(
            texts, batch_size=settings.local_batch_size, normalize_embeddings=True,
            convert_to_numpy=True, show_progress_bar=False,
        )
        return _validate_vectors(vectors, len(texts))


def embed_texts(texts: list[str]) -> list[list[float]]:
    """保持输入顺序；API 任一批失败时丢弃部分结果，整次调用转用本地模型。

    两端均使用 BGE-M3、1024 维 dense、无 query 指令、单位化向量。
    本地只读现有缓存或指定目录，绝不自动下载模型。
    """
    if not isinstance(texts, list) or any(not isinstance(t, str) or not t.strip() for t in texts):
        raise EmbeddingError("invalid_input", "texts 必须是非空文本组成的列表")
    if not texts:
        return []
    settings = EmbeddingSettings.from_env()
    try:
        return _validate_vectors(_embed_api(texts, settings), len(texts))
    except (APIError, EmbeddingError, ValueError, TypeError, AttributeError, TimeoutError) as api_error:
        # 不输出异常正文（可能含 key、请求内容或服务端响应）。
        logger.warning("embedding_api_fallback error_type=%s", type(api_error).__name__)
        try:
            return _validate_vectors(_embed_local(texts, settings), len(texts))
        except EmbeddingError:
            raise
        except (ImportError, OSError, RuntimeError, ValueError, TypeError) as local_error:
            timeout = isinstance(local_error, (TimeoutError, APITimeoutError))
            logger.error("embedding_local_failed error_type=%s", type(local_error).__name__)
            raise EmbeddingError(
                "timeout" if timeout else "unavailable",
                "API 和本地 BGE-M3 均不可用；请检查服务或本地模型配置", True,
            ) from local_error
