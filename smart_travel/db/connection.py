"""
db/connection.py — 数据库连接管理

提供统一的连接入口。所有 queries/ 下的函数必须通过 get_db() 获取连接，
禁止在查询函数中自行创建 sqlite3.connect()。

设计决策：
- row_factory = sqlite3.Row：结果集支持列名访问（row["name"]），
  上层代码不依赖列序，Schema 变更时更安全。
- 上下文管理器自动关闭连接，避免连接泄漏。
- 阶段一使用简单的每次新建连接方案；阶段三可在此替换为连接池。
"""
import sqlite3
from contextlib import contextmanager
from typing import Generator

from smart_travel.config import settings


@contextmanager
def get_db() -> Generator[sqlite3.Connection, None, None]:
    """
    获取数据库连接的上下文管理器。

    用法：
        with get_db() as conn:
            rows = conn.execute("SELECT ...").fetchall()
    """
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    # 开启 WAL 模式：写操作不阻塞读操作，对多工具并发查询友好
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
    finally:
        conn.close()


def check_connection() -> bool:
    """
    健康检查：验证数据库文件可访问且核心表存在。
    启动时调用，用于快速发现配置错误。
    """
    required_tables = {
        "accommodations", "attractions", "flights",
        "poi", "restaurants", "subway_stations", "trains",
    }
    try:
        with get_db() as conn:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
            existing = {row["name"] for row in rows}
            missing = required_tables - existing
            if missing:
                raise RuntimeError(f"数据库缺少以下表：{missing}")
        return True
    except Exception as e:
        raise RuntimeError(f"数据库连接失败：{e}") from e
