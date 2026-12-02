# BL-S-05 上云部署 · 课服核查（2026-12-02）

## 口径说明

课服组账号**无 rootless Docker** 时，不把「一条 `docker compose up` 公网裸端口」当作唯一完成标准。本组采用：

- Postgres：用户态 micromamba / pgdata
- API：`uv run uvicorn`，**仅监听 `127.0.0.1:8011`**
- 配置：仓库外 `runtime.env`
- 前端：`web/dist` 由 API 同源托管；更新用本机构建 + `scp`
- 访问：SSH 本地转发，不公网暴露业务端口

本地 / 有 Docker 的机器仍走 `deploy/docker-compose.yml`（见 `make up`）。

## 当日核查

| 检查项 | 结果 |
|---|---|
| `GET /api/health` | `{"status":"ok"}` |
| `GET /api/health/ready` | `ok`，`checks.config/db=ok` |
| Postgres 进程 | 组账号下运行中 |
| 启动脚本 | `~/bin/pku-start.sh` 存在 |
| 监听地址 | 已从 `0.0.0.0` 收紧为 `127.0.0.1` 并重启验证 |
| 前端产物 | `web/dist` 含 `index.html` / `assets` |

## 组员如何验证

```bash
ssh -N -L 8011:127.0.0.1:8011 -p <ssh端口> <组账号>@<课服>
# 浏览器：http://127.0.0.1:8011
```

密钥与密码不进仓库、不进本文档。
