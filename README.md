# PKUAllinOne · 北大百事通

> 把散落的北大信息，装进一个对话框——答案只来自知识库，并附来源。

- 项目是什么、为什么这么设计：[docs/项目介绍与规划.md](docs/项目介绍与规划.md)
- 分工与契约（每个目录是谁的领地）：[docs/roles/00-总览.md](docs/roles/00-总览.md)
- 本仓库当前状态：**示范 Demo 骨架**（[docs/roles/06-Demo示范实现指南.md](docs/roles/06-Demo示范实现指南.md)）——正式 monorepo 结构已就位，目录即领地，Demo 代码长在各岗位的领地里，开工后原地升级。

## 快速开始（放映模式：零 key、零数据库）

```bash
cp deploy/.env.example .env   # 默认 MOCK_LLM=1 MOCK_SEARCH=1
uv sync

# 前端（React + Vite + Tailwind；需 Node 18+）
cd web && npm install && npm run build && cd ..

uv run uvicorn server.api.main:app --port 8000
# 打开 http://127.0.0.1:8000，点三个示例问题
# 课程验收点：http://127.0.0.1:8000/test/hello 显示 hello world
```

前端开发热更新：`cd web && npm run dev`（5173 端口，`/api` 自动代理到本机 8000 的 uvicorn）。

## 冒险模式（全真 API）

1. `.env` 填 `DEEPSEEK_API_KEY` / `SILICONFLOW_API_KEY`，清空 `MOCK_*`
2. `docker compose -f deploy/docker-compose.yml up -d`（pgvector）
3. 手工收集页面放 `data/raw/` → 在 `pipeline/clean.py` 的 SOURCES 登记 → `uv run python -m pipeline.clean`
4. `uv run python -m server.retrieval.ingest`（入库）
5. `uv run python record.py`（录制三问 fixtures）
6. `.env` 改回 `MOCK_*=1` → 放映模式稳定复现
