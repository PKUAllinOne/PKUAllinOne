#!/usr/bin/env bash
# 本地一键：起 db+api（需 Docker）。在仓库根执行：bash deploy/dev-up.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if [[ ! -f .env ]]; then
  cp deploy/.env.example .env
  echo "已复制 deploy/.env.example → .env，请填入 API key 后重跑。"
  exit 1
fi
docker compose -f deploy/docker-compose.yml --env-file .env up -d --build
echo "等待 health…"
for _ in $(seq 1 30); do
  if curl -sf http://127.0.0.1:8000/api/health >/dev/null; then
    curl -s http://127.0.0.1:8000/api/health; echo
    curl -s http://127.0.0.1:8000/api/health/ready; echo
    exit 0
  fi
  sleep 1
done
echo "超时：请检查 docker compose logs" >&2
exit 1
