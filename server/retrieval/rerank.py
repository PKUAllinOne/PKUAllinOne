"""BGE 重排：API 或已有本地缓存；失败明确报错，不静默返回未重排结果。"""

import math
import os
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from threading import Lock

import httpx

from core import budget
from server.retrieval.settings import RetrievalSettings
from server.retrieval.types import RetrievalError, SearchHit

_LOCAL_LOCK = Lock()


@lru_cache(maxsize=1)
def _load_local_model(path: str, device: str, max_length: int):
    import torch
    from huggingface_hub import snapshot_download
    from sentence_transformers import CrossEncoder

    # 先解析成缓存目录，避免部分版本的 processor 探测在 repo ID 上发起联网请求。
    if not Path(path).is_dir():
        path = snapshot_download(path, local_files_only=True)
    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    return CrossEncoder(
        path, device=device, max_length=max_length, local_files_only=True, trust_remote_code=False,
        model_kwargs={"torch_dtype": torch.float16 if device.startswith("cuda") else torch.float32},
    )


def _rerank_local(query: str, hits: list[SearchHit], settings: RetrievalSettings) -> list[SearchHit]:
    try:
        import torch

        with _LOCAL_LOCK:
            model = _load_local_model(settings.local_path, settings.local_device,
                                      settings.local_max_length)
            # 正文优先，避免长标题占满截断窗口；窗口长度记录到评测配置。
            pairs = [(query, "\n".join(filter(None, [h["text"], h["title"], h["heading"]])))
                     for h in hits]
            scores = model.predict(pairs, batch_size=settings.local_batch_size,
                                   show_progress_bar=False, activation_fn=torch.nn.Sigmoid())
        values = [float(score) for score in scores]
        if len(values) != len(hits) or any(not math.isfinite(s) or not 0 <= s <= 1 for s in values):
            raise RetrievalError("invalid_response", "本地重排返回无效分数")
        ranked = [{**hit, "score": score} for hit, score in zip(hits, values, strict=True)]
        return sorted(ranked, key=lambda h: -h["score"])
    except RetrievalError:
        raise
    except (ImportError, OSError, RuntimeError, ValueError, TypeError) as exc:
        raise RetrievalError("unavailable", "本地 BGE 重排不可用；请检查缓存模型和设备配置", True) from exc


def rerank(query: str, hits: list[SearchHit], settings: RetrievalSettings, *,
           deadline=None, stop=None) -> list[SearchHit]:
    try:
        return budget.call(lambda: _rerank(query, hits, settings, deadline, stop),
                           deadline=deadline, stop=stop)
    except (TimeoutError, InterruptedError) as exc:
        raise RetrievalError("cancelled" if isinstance(exc, InterruptedError) else "timeout",
                             "重排预算已结束", True) from exc


def _rerank(query, hits, settings, deadline, stop):
    budget.check(deadline, stop)
    if deadline is not None:
        settings = replace(settings, rerank_timeout=budget.timeout(settings.rerank_timeout, deadline, stop))
    if not hits or settings.backend() == "none":
        return [dict(hit) for hit in hits]
    if settings.backend() == "local":
        return _rerank_local(query, hits, settings)
    key = os.getenv("SILICONFLOW_API_KEY", "").strip()
    if not key:
        raise RetrievalError("invalid_config", "API 重排需要 SILICONFLOW_API_KEY；本地可设置 RAG_RERANK_MODE=local")
    try:
        with httpx.Client(timeout=settings.rerank_timeout) as client:
            response = client.post(
                settings.rerank_base_url.rstrip("/") + "/rerank",
                headers={"Authorization": f"Bearer {key}"},
                json={"model": settings.rerank_model, "query": query,
                      "documents": ["\n".join(filter(None, [h["text"], h["title"], h["heading"]]))
                                    for h in hits],
                      "top_n": len(hits), "return_documents": False},
            )
            response.raise_for_status()
            results = response.json()["results"]
        if not isinstance(results, list) or len(results) != len(hits):
            raise ValueError
        ranked, seen = [], set()
        for item in results:
            index, score = item["index"], item["relevance_score"]
            if (type(index) is not int or not 0 <= index < len(hits) or index in seen
                    or type(score) not in (float, int) or not math.isfinite(score)
                    or not 0 <= score <= 1):
                raise ValueError
            seen.add(index)
            ranked.append((index, {**hits[index], "score": float(score)}))
        ranked.sort(key=lambda pair: (-pair[1]["score"], pair[0]))
        return [hit for _, hit in ranked]
    except httpx.TimeoutException as exc:
        raise RetrievalError("timeout", "重排服务超时", True) from exc
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        raise RetrievalError("unavailable", "重排服务返回错误", status == 429 or status >= 500) from exc
    except httpx.RequestError as exc:
        raise RetrievalError("unavailable", "重排服务暂不可用", True) from exc
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        raise RetrievalError("invalid_response", "重排响应的索引或分数无效") from exc
