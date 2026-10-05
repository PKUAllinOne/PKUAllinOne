"""向量化（core/embeddings）：BGE-M3，走硅基流动 OpenAI 兼容接口。

契约③ ingest 工具的设计原因：离线入库和在线查询共用这同一个函数，
从根上保证"两边 embedding 模型一致"（检索系统经典翻车点）。
"""

from openai import OpenAI

from core.config import SILICONFLOW_API_KEY


def embed_texts(texts: list[str]) -> list[list[float]]:
    if not SILICONFLOW_API_KEY:
        raise RuntimeError("未配置 SILICONFLOW_API_KEY（cp deploy/.env.example .env 并填写）")
    client = OpenAI(api_key=SILICONFLOW_API_KEY, base_url="https://api.siliconflow.cn/v1")
    resp = client.embeddings.create(model="BAAI/bge-m3", input=texts)
    return [d.embedding for d in resp.data]
