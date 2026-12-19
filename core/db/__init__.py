"""数据库连接 + 表结构（core/db：pipeline / server/retrieval 写，server 读——规划文档 8.1）。

表结构改动需通知所有人（core 是大家的）。
"""

import math
import os
import sys
from importlib import import_module
from importlib.util import find_spec
from time import monotonic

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
    # 结构化目录和正式开课独立存储；记录 JSONB 保留真实来源与可见性标记。
    """
    CREATE TABLE IF NOT EXISTS course_catalog (
        catalog_id TEXT PRIMARY KEY,
        record JSONB NOT NULL CHECK (jsonb_typeof(record) = 'object')
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS course_offerings (
        course_id TEXT NOT NULL,
        semester TEXT NOT NULL,
        record JSONB NOT NULL CHECK (jsonb_typeof(record) = 'object'),
        PRIMARY KEY (course_id, semester)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS material_catalog (
        material_id TEXT PRIMARY KEY,
        record JSONB NOT NULL CHECK (jsonb_typeof(record) = 'object')
    )
    """,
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
    """
    CREATE TABLE IF NOT EXISTS chat_turns (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id),
        session_id TEXT NOT NULL REFERENCES sessions(id),
        client_request_id TEXT,
        request_fingerprint TEXT NOT NULL,
        ordinal INT NOT NULL CHECK (ordinal > 0),
        user_message_id TEXT NOT NULL UNIQUE REFERENCES messages(id),
        assistant_message_id TEXT NOT NULL UNIQUE REFERENCES messages(id),
        status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed', 'cancelled')),
        error JSONB,
        execution_active BOOLEAN NOT NULL DEFAULT TRUE,
        lease_expires_at TIMESTAMPTZ NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        finished_at TIMESTAMPTZ,
        UNIQUE (user_id, client_request_id),
        UNIQUE (session_id, ordinal)
    )
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_chat_turn_running ON chat_turns(session_id) WHERE status = 'running'",
    "CREATE INDEX IF NOT EXISTS idx_chat_turn_active ON chat_turns(session_id) WHERE execution_active",
    # 图片附件元数据（契约④第四阶段；文件本体存仓库外 ATTACHMENT_STORAGE_DIR）
    """
    CREATE TABLE IF NOT EXISTS attachments (
        id         TEXT PRIMARY KEY,
        user_id    TEXT NOT NULL REFERENCES users(id),
        filename   TEXT NOT NULL DEFAULT '',
        mime       TEXT NOT NULL,
        size       INT NOT NULL CHECK (size > 0),
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        expires_at TIMESTAMPTZ NOT NULL,
        deleted_at TIMESTAMPTZ
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_attachments_user ON attachments(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_attachments_expires ON attachments(expires_at)",
    # 消息与图片附件关联（加法迁移；附件过期/清理后仍保留关联以便回填 expired=true）
    """
    CREATE TABLE IF NOT EXISTS message_attachments (
        message_id    TEXT NOT NULL REFERENCES messages(id),
        attachment_id TEXT NOT NULL REFERENCES attachments(id),
        position      INT NOT NULL,
        PRIMARY KEY (message_id, attachment_id)
    )
    """,
]


def connect(*, deadline: float | None = None):
    """连接和语句均受剩余请求预算限制；libpq 连接超时最小粒度为一秒。"""
    connection_timeout = int(os.getenv("RAG_DB_CONNECT_TIMEOUT", "5"))
    statement_timeout = int(os.getenv("RAG_DB_STATEMENT_TIMEOUT_MS", "10000"))
    if connection_timeout < 1 or statement_timeout < 1:
        raise ValueError("数据库超时必须为正数")
    if deadline is not None:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError("数据库调用预算已耗尽")
        connection_timeout = max(1, min(connection_timeout, math.ceil(remaining)))
        statement_timeout = max(1, min(statement_timeout, int(remaining * 1000)))
    return psycopg.connect(
        DATABASE_URL, connect_timeout=connection_timeout,
        options=f"-c statement_timeout={statement_timeout}",
    )


def init_schema(conn) -> None:
    with conn.cursor() as cur:
        for stmt in DDL_STATEMENTS:
            cur.execute(stmt)


def vec_str(vec: list[float]) -> str:
    """vector 字面量字符串 + SQL cast，免去 numpy 依赖；正式版可换 pgvector 官方适配器。"""
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
