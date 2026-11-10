"""server/agent：问答与智能体（Agent 与提示词岗的领地）。

LangGraph 固定流水线（也是 Agent 框架选型的第一个 spike——总览待定清单 #4）：
线性图先表达固定流水线，将来加循环和分支就升级成智能体循环，框架不用换。
"""

from server.agent.stream import stream_reply

__all__ = ["stream_reply"]
