"""本地冒烟（不连数据库、不起服务）：验证图片能进视觉模型、流式生成能拿到 usage。

用法（仓库根目录，CMD）：
    uv run python scripts\\smoke_agent_vision_usage.py [图片路径]

- 需要仓库根目录 .env 里有 DEEPSEEK_API_KEY；
- 读图还需要 DEEPSEEK_VISION_MODEL（留空时脚本会跳过读图，提示"未启用"）；
- 不跑完整 Agent 检索链（那需要本地 pgvector），只验证两个新增边界。
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path

from core.config import DEEPSEEK_VISION_MODEL
from core.llm import chat_stream
from server.agent.attachments import normalize
from server.agent.vision import describe_images

# 1x1 透明 PNG：只证明链路通，模型大概率说看不清；要看真实效果请传一张截图路径。
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def vision_part(path: Path) -> None:
    print(f"\n[vision] model={DEEPSEEK_VISION_MODEL.strip() or '(未配置)'} file={path}")
    if not DEEPSEEK_VISION_MODEL.strip():
        print("[vision] 跳过：DEEPSEEK_VISION_MODEL 为空。此时 Agent 会如实说'看不了图'，不会编造。")
        return
    images = normalize([{"id": "smoke", "mime": "image/png", "data": path.read_bytes()}])
    usage: dict = {}
    try:
        notes = describe_images("这张图片里写了什么？请逐行转写。", images, usage=usage)
    except Exception as exc:  # noqa: BLE001 -- 冒烟脚本把模型边界异常直接打给人看
        print(f"[vision] 失败：{type(exc).__name__}: {exc}")
        return
    print("[vision] 转写：", notes[:500])
    print("[vision] usage：", usage or "（上游未返回 usage → Agent 会兜底估算）")


def stream_part() -> None:
    print("\n[stream] 流式生成 + usage 采集")
    usage: dict = {}
    try:
        text = "".join(chat_stream(
            [{"role": "user", "content": "用一句话说明你现在在测试流式 token 统计。"}],
            usage=usage))
    except Exception as exc:  # noqa: BLE001
        print(f"[stream] 失败：{type(exc).__name__}: {exc}")
        return
    print("[stream] 回答：", text[:120])
    print("[stream] usage：", usage or "（上游未返回 usage）")


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if path is not None and not path.is_file():
        raise SystemExit(f"找不到图片：{path}")
    if path is None:
        print("[default] 未传图片路径，使用 1x1 PNG（链路通但内容看不清）")
        path = Path("_smoke_1x1.png")
        path.write_bytes(PNG_1X1)
    try:
        vision_part(path)
        stream_part()
    finally:
        if path.name == "_smoke_1x1.png":
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
