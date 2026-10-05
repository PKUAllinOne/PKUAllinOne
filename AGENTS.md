# AGENTS.md —— 给 AI 编程助手的组规

> 你（AI 助手）在本仓库干活前必须先读本文档。完整背景见 [docs/项目介绍与规划.md](docs/项目介绍与规划.md) 和 [docs/roles/00-总览.md](docs/roles/00-总览.md)。
> （本文档是示范 Demo 期的最小版，项目管理岗负责持续完善。）

## 红线

1. **`contracts/` 是契约**（schema / openapi），只能加不能随便改删；任何改动必须过会——不许擅自修改；
2. **配置全部外置**：key、连接串只走 `.env`（模板在 `deploy/.env.example`）；代码里硬编码 = PR 拒绝（规划文档 8.4）；
3. **依赖只准单向**：`server/api → server/agent → server/retrieval → core`，`pipeline → core`；禁止回头引用；
4. **`data/` 不进 git**；唯一例外是 `eval/` 的评测集（人工标注资产，必须进版本管理）；
5. **mock 只能长在契约接口上**：同签名的假实现 + fixtures 回放，用环境变量切换；不许散落成 if 分支（docs/roles/06 §二）。

## 领地

目录即领地（见 docs/roles/00 §三的角色卡）：`crawler/<域>/`、`pipeline/<域>/` 属数据域负责人；`server/retrieval/` 属 RAG 架构岗；`server/agent/` 属 Agent 岗；`server/api/` + `deploy/` 属后端服务岗；`web/` 属前端；`core/` 是大家共同维护的基础设施，改动需通知所有人。跨领地改动走 PR 并 @ 领地主人。
