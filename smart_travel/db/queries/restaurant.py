"""
db/queries/restaurant.py — 餐厅数据查询

覆盖 restaurants 表。
cuisine 枚举值（来自 Schema 说明）：东南亚菜、北京菜、西餐、川菜 等
"""
from typing import Optional

from smart_travel.db.connection import get_db


def query_restaurants(
    city: str,
    cuisine: Optional[str] = None,
    max_price: Optional[float] = None,
    open_at: Optional[str] = None,
    limit: int = 10,
) -> list[dict]:
    """
    查询指定城市的餐厅。

    Args:
        city:      城市名，精确匹配
        cuisine:   菜系关键词（模糊匹配），如"川菜"、"西餐"
        max_price: 人均价格上限
        open_at:   时间字符串（如"19:00"），只返回该时间营业的餐厅；
                   注意：跨天营业（如 22:00-02:00）此处不处理，保守过滤
        limit:     返回条数上限
    """
    sql = """
        SELECT
            id,
            name,
            cuisine,
            price,
            opentime,
            endtime,
            recommendedfood,
            city,
            lat,
            lon
        FROM restaurants
        WHERE city = ?
    """
    params: list = [city]

    if cuisine is not None:
        sql += " AND cuisine LIKE ?"
        params.append(f"%{cuisine}%")

    if max_price is not None:
        sql += " AND price <= ?"
        params.append(max_price)

    if open_at is not None:
        # 简单时间范围过滤：opentime <= open_at <= endtime
        sql += " AND opentime <= ? AND endtime >= ?"
        params.extend([open_at, open_at])

    sql += " ORDER BY price ASC LIMIT ?"
    params.append(limit)

    with get_db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]
