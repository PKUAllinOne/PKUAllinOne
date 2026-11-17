"""数据库连接 + 表结构（core/db：pipeline / server/retrieval 写，server 读——规划文档 8.1）。

表结构改动需通知所有人（core 是大家的）。
"""

import os
import sys
from importlib import import_module
from importlib.util import find_spec

from core.config import DATABASE_URL

# Windows 中已安装的 PyArrow 与 psycopg-binary 包含同名原生库；当前环境实测
# driver 先加载会使后续 PyArrow import 发生 access violation。提前加载现有 Arrow，
# 不新增此依赖、不加载模型；没有安装 Arrow 或非 Windows 时不做任何事。
if sys.platform == "win32" and find_spec("pyarrow") is not None:
    import_module("pyarrow")

psycopg = import_module("psycopg")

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
    # 兼容已有 Demo 库的加法迁移；不删除表或现有列。
    "ALTER TABLE documents ADD COLUMN IF NOT EXISTS source_type TEXT",
    "ALTER TABLE documents ADD COLUMN IF NOT EXISTS published_at TIMESTAMPTZ",
    "ALTER TABLE documents ADD COLUMN IF NOT EXISTS content_hash TEXT",
    "ALTER TABLE chunks ADD COLUMN IF NOT EXISTS extra JSONB DEFAULT '{}'",
    """
    UPDATE documents SET source_type = 'official'
    WHERE source_type IS NULL AND domain = 'jiaowu-web'
      AND source_url LIKE 'https://dean.pku.edu.cn/%'
    """,
    # 自建账号 + 会话落库（契约④；加法迁移，不改知识库表）
    """
    CREATE TABLE IF NOT EXISTS users (
        id            TEXT PRIMARY KEY,
        account       TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sessions (
        id         TEXT PRIMARY KEY,
        user_id    TEXT NOT NULL REFERENCES users(id),
        title      TEXT NOT NULL DEFAULT '',
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS messages (
        id         TEXT PRIMARY KEY,
        session_id TEXT NOT NULL REFERENCES sessions(id),
        role       TEXT NOT NULL,
        content    TEXT NOT NULL,
        status     TEXT NOT NULL,
        sources    JSONB NOT NULL DEFAULT '[]',
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_sessions_user_updated ON sessions(user_id, updated_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_messages_session_created ON messages(session_id, created_at)",
]


def connect():
    """每人各自本地起的 pgvector（docker compose -f deploy/docker-compose.yml up -d）。"""
    return psycopg.connect(
        DATABASE_URL, connect_timeout=int(os.getenv("RAG_DB_CONNECT_TIMEOUT", "5")),
        options=f"-c statement_timeout={int(os.getenv('RAG_DB_STATEMENT_TIMEOUT_MS', '10000'))}",
    )


def init_schema(conn) -> None:
    with conn.cursor() as cur:
        for stmt in DDL_STATEMENTS:
            cur.execute(stmt)


def vec_str(vec: list[float]) -> str:
    """vector 字面量字符串 + SQL cast，免去 numpy 依赖；正式版可换 pgvector 官方适配器。"""
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
