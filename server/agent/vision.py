"""图片转写：只在 read_images 节点调用一次视觉模型。

图片本身只存在于这次调用的消息里；图状态、工具循环和回答历史只保留转写文本，
因此 assistant 消息永远不会带图。型号来自 `.env` 的 `DEEPSEEK_VISION_MODEL`。
"""

from __future__ import annotations

from core.config import DEEPSEEK_VISION_MODEL
from core.llm import chat_vision
from server.agent.attachments import ImageAttachment
from server.agent.prompts import VISION_QUESTION, VISION_SYSTEM


def vision_model() -> str:
    """调用时读取，便于测试打桩与部署前调整；空值表示本环境不启用图片问答。"""
    return DEEPSEEK_VISION_MODEL.strip()


def describe_images(question: str, images: list[ImageAttachment], *,
                    deadline=None, stop=None, usage: dict | None = None) -> str:
    parts: list[dict] = [{"type": "text",
                          "text": VISION_QUESTION.format(question=question,
                                                         count=len(images))}]
    parts.extend({"type": "image_url", "image_url": {"url": image.data_url()}}
                 for image in images)
    messages = [
        {"role": "system", "content": VISION_SYSTEM},
        {"role": "user", "content": parts},
    ]
    return chat_vision(messages, model=vision_model(), deadline=deadline, stop=stop,
                       usage=usage).strip()
