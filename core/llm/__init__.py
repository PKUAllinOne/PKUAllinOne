"""DeepSeek 客户端（core/llm）。

prompt 不在这里——prompt 属于 server/agent（Agent 岗领地）；
这里只提供"消息进、文本出"的客户端：流式给回答，非流式给 query 改写这类短任务，
`chat_tools` 给 Agent 的 ReAct 循环选工具。
"""

from core.llm.client import LLMError, chat, chat_stream, chat_tools, chat_vision

__all__ = ["LLMError", "chat", "chat_stream", "chat_tools", "chat_vision"]
