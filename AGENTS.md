# AGENTS.md —— 给 AI 编程助手的组规

> 你（AI 助手）在本仓库干活前必须先读本文档。完整背景见 [docs/项目介绍与规划.md](docs/项目介绍与规划.md) 和 [docs/roles/00-总览.md](docs/roles/00-总览.md)。
> （项目管理岗负责持续完善。）

## 红线

1. **`contracts/` 是契约**（schema / openapi），只能加不能随便改删；任何改动必须过会——不许擅自修改；
2. **配置全部外置**：key、连接串只走 `.env`（模板在 `deploy/.env.example`）；代码里硬编码 = PR 拒绝（规划文档 8.4）；
3. **依赖只准单向**：`server/api → server/agent → server/retrieval → core`，`pipeline → core`；禁止回头引用；
4. **Demo 期的 `data/` 进 git**：`data/raw/`（手工收集的原始页面）和 `data/clean/`（清洗产物）都提交，保证 clone 下来就能复现整条链路；日后数据量变大（批量爬取、大附件）再开会定忽略策略。`eval/` 评测集是人工标注资产，同样必须进版本管理；
5. **打桩只能长在契约接口上**：测试用同签名的假实现（monkeypatch/依赖注入）；不许在业务代码里散落 if 真假分支；

## 领地

目录即领地（见 docs/roles/00 §三的角色卡）：`crawler/<域>/`、`pipeline/<域>/` 属数据域负责人；`server/retrieval/` 属 RAG 架构岗；`server/agent/` 属 Agent 岗；`server/api/` + `deploy/` 属后端服务岗；`web/` 属前端；`core/` 是大家共同维护的基础设施，改动需通知所有人。跨领地改动走 PR 并 @ 领地主人。

## 环境与 key（规划文档 8.4）

- 配置只走 `.env`（模板在 `deploy/.env.example`）：key、连接串不进代码、不进 git、不进聊天记录和文档；
- **环境分档**：`APP_ENV`（`dev` / `ci` / `staging` / `production`）。`staging` / `production` 启动期强制校验（缺 key、`DATABASE_URL` 指着开发库 `pku_demo` 时拒绝启动）；共享环境配置放**仓库外**（如 `/etc/pkuallinone/`），见 [deploy/README.md](deploy/README.md) §0。写共享库的破坏性操作（如 `ingest`）须显式确认；
- 数据库各自本地起：`docker compose -f deploy/docker-compose.yml up -d`，不维护共享开发库；
- **定时任务的例外**：写共享库的破坏性操作默认要显式确认，只有满足下面全部条件的定时任务可以免确认——① 只写本域数据、下线范围按 `domain` 限定（见契约③ §4.1）；② 先全量校验再写库，任一输入不合格整批不写；③ 失败回滚并保留旧版本，留可追溯日志；④ 开关与频率外置到 `.env`，共享环境是否开启由项目管理岗拍板。人工执行的 `ingest` / `retire_documents` 仍然必须显式确认；
- API key（DeepSeek / 硅基流动）各自申请、各自保管，放各自本地 `.env`；不搞统一分发。

## 依赖

- **不随手引入新依赖**：加依赖必须在 PR 里写明理由（干什么用、现有依赖为什么不够），review 通过才合入；
- Python 依赖统一走 `uv`（改 `pyproject.toml` 后 `uv sync`）；前端依赖只进 `web/package.json`。

## 分支与提交（规划文档 8.2）

- main 永远可用：改动一律走分支 + PR，至少一人 review 通过才能合并（目前仓库为私有，GitHub 免费版不支持强制分支保护，此条暂靠自觉；转公开后由项目管理岗在仓库设置里启用）；
- 分支命名：`feat/<做什么>` / `fix/<修什么>` / `docs/<主题>`，小写、中划线分隔；
- commit message：`feat|fix|docs|chore: 一句话说清改了什么`（中文即可）；
- 发 PR 按 `.github/PULL_REQUEST_TEMPLATE.md` 填。

## 测试

- 跑法：`uv run pytest`（CI 同款，见 `.github/workflows/ci.yml`）；
- 进 main 的代码带基本测试：新函数至少覆盖一条正常路径；动契约的 PR 必须连测试一起改；
- 测试不依赖外部服务：不连真数据库、不调真 API（在契约接口上打桩，示例见 `tests/`）。
