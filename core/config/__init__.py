"""全局配置（core/config）。规划文档 8.4：配置全部外置 .env，代码里硬编码是 PR 红线。

环境分档（`APP_ENV`）：`dev`（默认）/ `ci` / `staging` / `production`。
`staging`、`production` 是共享环境，启动期强制校验配置完整性（fail-fast，见
`assert_runtime_config`）；共享环境的配置文件放服务器仓库外（`/etc/pkuallinone/`），不进 git。
"""

import os
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")  # 显式从仓库根加载

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
SILICONFLOW_API_KEY = os.getenv("SILICONFLOW_API_KEY", "")
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://pku:pku@localhost:5432/pku_demo")

DATA_DIR = ROOT / "data"
CONTRACTS_DIR = ROOT / "contracts"

APP_ENVS = ("dev", "ci", "staging", "production")
SHARED_ENVS = ("staging", "production")


def app_env() -> str:
    """调用时读取（而非 import 时缓存），便于测试打桩与部署前调整。"""
    env = os.getenv("APP_ENV", "dev").strip() or "dev"
    if env not in APP_ENVS:
        raise RuntimeError(f"APP_ENV 只能是 {APP_ENVS} 之一，当前为 {env!r}")
    return env


def is_shared_env() -> bool:
    return app_env() in SHARED_ENVS


def target_db_name() -> str:
    """DATABASE_URL 里的库名（不含路径斜杠）；用于防呆与启动校验。"""
    return urlparse(os.getenv("DATABASE_URL", "")).path.lstrip("/")


def assert_runtime_config() -> None:
    """启动期校验：共享环境缺配置直接拒绝启动，不静默降级。

    宁可容器起不来（日志写明缺什么），也不能带着空 key 或开发库连线上服务。
    dev / ci 不做约束——本地没填 key 也能跑测试、看页面。
    """
    env = app_env()
    if env not in SHARED_ENVS:
        return
    problems = []
    if not os.getenv("DEEPSEEK_API_KEY", "").strip():
        problems.append("缺少 DEEPSEEK_API_KEY")
    if not os.getenv("SILICONFLOW_API_KEY", "").strip():
        problems.append("缺少 SILICONFLOW_API_KEY")
    if not os.getenv("JWT_SECRET", "").strip():
        problems.append("缺少 JWT_SECRET")
    name = target_db_name()
    if not name:
        problems.append("缺少 DATABASE_URL")
    elif name == "pku_demo":
        problems.append(f"DATABASE_URL 指向开发库 pku_demo——{env} 须使用独立库（如 pku_prod）")
    if problems:
        raise RuntimeError(f"启动配置不合法（APP_ENV={env}）：" + "；".join(problems))


def jwt_secret() -> str:
    """HS256 签名密钥；共享环境由 assert_runtime_config 强制要求，dev 可走模板占位。"""
    secret = os.getenv("JWT_SECRET", "").strip()
    if secret:
        return secret
    if is_shared_env():
        raise RuntimeError(f"启动配置不合法（APP_ENV={app_env()}）：缺少 JWT_SECRET")
    # 仅本地/CI 默认：切勿用于共享环境（≥32 字节以满足 HS256 建议）
    return "dev-only-jwt-secret-change-me-32b!!"


def env_float(name: str, default: float) -> float:
    """数值型环境变量；未配置取默认，配置了就按原样解析（非法值启动即炸）。"""
    raw = os.getenv(name, "").strip()
    return float(raw) if raw else default
