# 常用部署目标（仓库根执行）。Windows 可用 Git Bash / WSL。
.PHONY: up down health smoke-concurrent

up:
	bash deploy/dev-up.sh

down:
	docker compose -f deploy/docker-compose.yml down

health:
	curl -s http://127.0.0.1:8000/api/health; echo
	curl -s http://127.0.0.1:8000/api/health/ready; echo

smoke-concurrent:
	uv run python scripts/smoke_concurrent_chat.py
