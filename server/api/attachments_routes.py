"""POST /api/attachments 与 /api/chat 的附件校验（契约④第四阶段）。

文件本体存仓库外 `ATTACHMENT_STORAGE_DIR`，元数据进 `attachments` 表；
格式按文件内容 magic bytes 判断（复用 server/agent/attachments.py），不看文件名与声明 MIME。
大小、条数上限与保留期由 `.env` 配置。
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, UploadFile

from core.db import connect
from server.agent.attachments import sniff_image_mime
from server.api.deps import RequireUser
from server.api.errors import ApiHTTPError

router = APIRouter()

DEFAULT_MAX_BYTES = 5 * 1024 * 1024
DEFAULT_MAX_PER_MESSAGE = 8
DEFAULT_RETENTION_HOURS = 24


@dataclass(frozen=True)
class AttachmentRow:
    id: str
    user_id: str
    filename: str
    mime: str
    size: int
    created_at: datetime
    expires_at: datetime
    deleted_at: datetime | None


def _positive_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} 必须为正整数") from exc
    if value <= 0:
        raise ValueError(f"{name} 必须为正整数")
    return value


def max_bytes() -> int:
    return _positive_int("ATTACHMENT_MAX_BYTES", DEFAULT_MAX_BYTES)


def max_per_message() -> int:
    return _positive_int("ATTACHMENT_MAX_PER_MESSAGE", DEFAULT_MAX_PER_MESSAGE)


def retention_hours() -> int:
    return _positive_int("ATTACHMENT_RETENTION_HOURS", DEFAULT_RETENTION_HOURS)


def storage_dir() -> Path:
    configured = os.getenv("ATTACHMENT_STORAGE_DIR", "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".pkuallinone" / "attachments"


def _dt_iso(value: datetime) -> str:
    if value.tzinfo is None:
        return value.isoformat() + "Z"
    return value.isoformat()


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def attachment_to_dict(row: AttachmentRow, *, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    expired = row.deleted_at is not None or _aware(row.expires_at) <= _aware(now)
    return {
        "id": row.id,
        "filename": row.filename,
        "mime": row.mime,
        "size": row.size,
        "created_at": _dt_iso(row.created_at),
        "expires_at": _dt_iso(row.expires_at),
        "expired": expired,
    }


def _file_path(attachment_id: str) -> Path:
    return storage_dir() / attachment_id


def _write_file(attachment_id: str, data: bytes) -> None:
    root = storage_dir()
    root.mkdir(parents=True, exist_ok=True)
    temp = root / f".{attachment_id}.tmp"
    temp.write_bytes(data)
    temp.replace(root / attachment_id)


def create_attachment(user_id: str, attachment_id: str, *, filename: str, mime: str,
                      size: int, expires_at: datetime) -> AttachmentRow:
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO attachments (id, user_id, filename, mime, size, expires_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING id, user_id, filename, mime, size, created_at, expires_at, deleted_at
            """,
            (attachment_id, user_id, filename, mime, size, expires_at),
        )
        row = cur.fetchone()
        conn.commit()
    assert row is not None
    return AttachmentRow(*row)


def get_attachment(attachment_id: str) -> AttachmentRow | None:
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, user_id, filename, mime, size, created_at, expires_at, deleted_at
            FROM attachments WHERE id = %s
            """,
            (attachment_id,),
        )
        row = cur.fetchone()
    return AttachmentRow(*row) if row is not None else None


def _clean_filename(name: str | None) -> str:
    if not name:
        return ""
    base = name.replace("\\", "/").rsplit("/", 1)[-1].strip()
    return base[:200]


@router.post("/api/attachments", status_code=201)
async def upload_attachment(user: RequireUser,
                            file: Annotated[UploadFile, File()]) -> dict:
    limit = max_bytes()
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise ApiHTTPError(413, "attachment_too_large", "图片附件超过大小上限", retryable=False)
    mime = sniff_image_mime(data) if data else None
    if mime is None:
        raise ApiHTTPError(415, "unsupported_media_type",
                           "图片附件只支持 JPEG / PNG / GIF / WebP", retryable=False)
    attachment_id = f"att-{uuid.uuid4().hex[:16]}"
    now = datetime.now(UTC)
    expires_at = now + timedelta(hours=retention_hours())
    _write_file(attachment_id, data)
    try:
        row = create_attachment(user.id, attachment_id,
                                filename=_clean_filename(file.filename),
                                mime=mime, size=len(data), expires_at=expires_at)
    except Exception:
        try:
            _file_path(attachment_id).unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return attachment_to_dict(row, now=now)


def load_attachments_for_chat(user_id: str, ids: list[str]) -> list[dict]:
    """校验归属、条数与有效期后读成 bytes；任何不合法统一按 invalid_request 拒绝。"""
    if not ids:
        return []
    if len(ids) > max_per_message():
        raise ApiHTTPError(400, "invalid_request", "图片附件数量超过上限", retryable=False)
    now = datetime.now(UTC)
    payloads: list[dict] = []
    for raw_id in ids:
        attachment_id = raw_id.strip() if isinstance(raw_id, str) else ""
        if not attachment_id:
            raise ApiHTTPError(400, "invalid_request", "图片附件标识无效", retryable=False)
        row = get_attachment(attachment_id)
        if row is None or row.user_id != user_id:
            raise ApiHTTPError(400, "invalid_request",
                               "图片附件不存在或不属于当前用户", retryable=False)
        if row.deleted_at is not None or _aware(row.expires_at) <= now:
            raise ApiHTTPError(400, "invalid_request", "图片附件已过期，请重新上传", retryable=False)
        try:
            data = _read_file(row.id)
        except FileNotFoundError as exc:
            raise ApiHTTPError(400, "invalid_request",
                               "图片附件已过期，请重新上传", retryable=False) from exc
        if not data:
            raise ApiHTTPError(400, "invalid_request", "图片附件已过期，请重新上传", retryable=False)
        payloads.append({"id": row.id, "mime": row.mime, "data": data})
    return payloads


def _read_file(attachment_id: str) -> bytes:
    return _file_path(attachment_id).read_bytes()
