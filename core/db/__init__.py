"""数据库连接 + 表结构（core/db：pipeline / server/retrieval 写，server 读——规划文档 8.1）。

表结构改动需通知所有人（core 是大家的）。
"""

import psycopg

from core.config import DATABASE_URL

DDL_STATEMENTS = [
    # pgvector 镜像只带扩展二进制，不自动装——首次入库时激活
    "CREATE EXTENSION IF NOT EXISTS vector",
    """
    CREATE TABLE IF NOT EXISTS documents (
        doc_id      TEXT PRIMARY KEY,
        domain      TEXT NOT NULL,
        source_url  TEXT NOT NULL,
        department  TEXT NOT NULL,
        category    TEXT NOT NULL,
        title       TEXT NOT NULL,
        content     TEXT NOT NULL,
        raw_path    TEXT,
        fetched_at  TEXT,
        cleaned_at  TEXT,
        extra       JSONB DEFAULT '{}'
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS chunks (
        chunk_id     TEXT PRIMARY KEY,
        doc_id       TEXT NOT NULL REFERENCES documents(doc_id),
        text         TEXT NOT NULL,
        heading      TEXT,
        section_path TEXT,
        order_in_doc INT,
        embedding    vector(1024)   -- BGE-M3 输出维度
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id)",
]


def connect():
    """每人各自本地起的 pgvector（docker compose -f deploy/docker-compose.yml up -d）。"""
    return psycopg.connect(DATABASE_URL)


def init_schema(conn) -> None:
    with conn.cursor() as cur:
        for stmt in DDL_STATEMENTS:
            cur.execute(stmt)


def vec_str(vec: list[float]) -> str:
    """vector 字面量字符串 + SQL cast，免去 numpy 依赖；正式版可换 pgvector 官方适配器。"""
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
