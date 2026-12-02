#!/usr/bin/env bash
# 课服无 Docker 时的启动示例（复制到 ~/bin/pku-start.sh 后按本机路径改）。
# 不要把真实 key 写进本文件；key 只放仓库外 runtime.env。
set -euo pipefail

ROOT="${PKU_ROOT:-$HOME/PKUAllinOne}"
ENV_FILE="${PKU_ENV_FILE:-$HOME/pkuallinone-env/runtime.env}"
PORT="${PKU_PORT:-8011}"

cd "$ROOT"
# shellcheck disable=SC1090
set -a; source "$ENV_FILE"; set +a

export PATH="${HOME}/.local/bin:${PATH}"
if command -v micromamba >/dev/null 2>&1; then
  eval "$(micromamba shell hook -s bash)"
  micromamba activate "${PKU_MAMBA_ENV:-pku}" || true
fi

# 确保 Postgres 已起（路径按课服实际 pgdata 调整）
# pg_ctl -D "$HOME/apps/pgdata" -l "$HOME/apps/pgdata/logfile" status || \
#   pg_ctl -D "$HOME/apps/pgdata" -l "$HOME/apps/pgdata/logfile" start

pkill -f "uvicorn server.api.main:app --host .* --port ${PORT}" 2>/dev/null || true
sleep 1
nohup uv run uvicorn server.api.main:app --host 127.0.0.1 --port "$PORT" \
  >"$HOME/pkuallinone-env/uvicorn.log" 2>&1 &
echo "started pid=$! port=$PORT"
sleep 1
curl -sf "http://127.0.0.1:${PORT}/api/health" || true
echo
