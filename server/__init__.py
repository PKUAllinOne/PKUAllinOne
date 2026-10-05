"""server：后端三块职责同住，内部按职责分层（规划文档 8.1）。

依赖只准单向：server/api → server/agent → server/retrieval → core（AGENTS.md 红线 #3）。
"""
