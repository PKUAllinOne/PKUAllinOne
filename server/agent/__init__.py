"""server/agent：问答与智能体（Agent 与提示词岗的领地）。

对 API 层只暴露一个入口 `stream_reply`（契约④ 内部事件，done 由 API 层发），
`run_agent` 是非流式入口，给单测和评测脚本用。

LangGraph 智能体循环：resolve（多轮上下文）→ plan ⇄ act（工具选择与调用）→
generate → format。工具面在 `tools.py` 注册（search / query_table），
循环次数和时间预算在这里结构性封顶，不靠提示词求模型别转圈。
"""

from server.agent.graph import run_agent
from server.agent.stream import stream_reply

__all__ = ["run_agent", "stream_reply"]
