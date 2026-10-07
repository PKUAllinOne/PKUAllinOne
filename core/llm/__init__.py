"""DeepSeek 客户端（core/llm）。

prompt 不在这里——prompt 属于 server/agent（Agent 岗领地）；
这里只提供"消息进、token 流出"的客户端，真实现 / mock 同接口（docs/demo/Demo示范实现指南 §二）。
"""

from core.llm.client import chat_stream

__all__ = ["chat_stream"]
