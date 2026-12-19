"""用户图片附件：后端把附件读成 bytes 传进来，这里按文件内容嗅探格式。

图片只用于本轮视觉模型转写，绝不进入 assistant 消息，也不留在图状态里被后续轮次复用。
大小、条数与保留期由后端岗在 `.env` 里控制，Agent 只读取；格式按契约④只认
JPEG / PNG / GIF / WebP，声明 MIME 与实际内容不符时以内容为准。
"""

from __future__ import annotations

import base64
from dataclasses import dataclass

from server.agent.errors import AgentError

_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)


def sniff_image_mime(data: bytes) -> str | None:
    """按文件内容判断图片类型；不认识的返回 None，不看文件名与声明 MIME。"""
    for magic, mime in _MAGIC:
        if data.startswith(magic):
            return mime
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@dataclass(frozen=True)
class ImageAttachment:
    id: str
    mime: str
    data: bytes

    def data_url(self) -> str:
        return f"data:{self.mime};base64,{base64.b64encode(self.data).decode('ascii')}"


def normalize(payloads: list | None) -> list[ImageAttachment]:
    """把 API 传来的附件载荷规范成图片列表；不支持的内容直接拒绝，不猜。"""
    images: list[ImageAttachment] = []
    for index, raw in enumerate(payloads or [], start=1):
        if not isinstance(raw, dict):
            raise AgentError("invalid_request", "图片附件格式无效", False)
        data = raw.get("data")
        if not isinstance(data, (bytes, bytearray)) or not data:
            raise AgentError("unsupported_media_type", "图片附件内容为空", False)
        mime = sniff_image_mime(bytes(data))
        if mime is None:
            raise AgentError("unsupported_media_type",
                             "图片附件只支持 JPEG / PNG / GIF / WebP", False)
        images.append(ImageAttachment(str(raw.get("id") or f"image_{index}"),
                                      mime, bytes(data)))
    return images
