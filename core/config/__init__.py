"""全局配置（core/config）。规划文档 8.4：配置全部外置 .env，代码里硬编码是 PR 红线。

mock 开关（docs/demo/Demo示范实现指南 §二）在**调用时**读取环境变量，
因此 record.py 可以在运行前把开关强制切到真实现。
"""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")  # 显式从仓库根加载

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
SILICONFLOW_API_KEY = os.getenv("SILICONFLOW_API_KEY", "")
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://pku:pku@localhost:5432/pku_demo")

DATA_DIR = ROOT / "data"
CONTRACTS_DIR = ROOT / "contracts"


def mock_llm() -> bool:
    return os.getenv("MOCK_LLM", "").strip() == "1"


def mock_search() -> bool:
    return os.getenv("MOCK_SEARCH", "").strip() == "1"
