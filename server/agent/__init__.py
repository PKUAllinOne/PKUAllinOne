"""server/agent：问答与智能体（Agent 与提示词岗的领地）。

对 API 层只暴露一个入口 `stream_reply`（契约④ 内部事件，done 由 API 层发）。

LangGraph 固定流水线（也是 Agent 框架选型的第一个 spike——总览待定清单 #4）：
rewrite → retrieve → generate → format。加循环和分支（工具选择、检索自检重查）时
在这里升级成智能体循环，框架不用换。
"""

from server.agent.stream import stream_reply

__all__ = ["stream_reply"]
