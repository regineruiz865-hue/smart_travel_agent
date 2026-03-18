"""
config.py — 全局配置单例

所有模块统一通过 `from smart_travel.config import settings` 获取配置，
禁止在其他模块中直接读取环境变量或硬编码任何参数。
"""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── LLM ──────────────────────────────────────────
    llm_api_key: str = "sk-placeholder"
    llm_api_base: str = "https://api.deepseek.com"
    llm_model: str = "deepseek-chat"
    llm_temperature: float = 0.3

    # ── 数据库 ────────────────────────────────────────
    db_path: str = "D:\\PyCharm Files\\Travel\\travel_wisdom.db"

    # ── Agent 控制 ────────────────────────────────────
    max_retries: int = 3
    max_tool_calls: int = 10

    # ── 工具层默认值 ──────────────────────────────────
    default_result_limit: int = 8   # 工具函数默认返回条数上限


# 全局单例：整个应用共用同一个实例
settings = Settings()
