"""
db/queries/attraction.py — 景点数据查询

覆盖 attractions 表。
type 枚举值（来自 Schema 说明）：游乐园、历史古迹、人文景观、商业街区 等
"""
from typing import Optional

from smart_travel.db.connection import get_db


def query_attractions(
    city: str,
    type_keyword: Optional[str] = None,
    max_price: Optional[float] = None,
    max_min_hours: Optional[float] = None,
    limit: int = 10,
) -> list[dict]:
    """
    查询指定城市的景点。

    Args:
        city:          城市名，精确匹配
        type_keyword:  景点类型关键词（模糊匹配），如"历史"、"商业"
        max_price:     门票价格上限（含），0 表示只查免费景点
        max_min_hours: 推荐最短游览时间上限，用于过滤"当天剩余时间够用"的景点
        limit:         返回条数上限
    """
    sql = """
        SELECT
            id,
            name,
            type,
            price,
            recommendmintime AS min_hours,
            recommendmaxtime AS max_hours,
            opentime,
            endtime,
            city,
            lat,
            lon
        FROM attractions
        WHERE city = ?
    """
    params: list = [city]

    if type_keyword is not None:
        sql += " AND type LIKE ?"
        params.append(f"%{type_keyword}%")

    if max_price is not None:
        sql += " AND price <= ?"
        params.append(max_price)

    if max_min_hours is not None:
        sql += " AND recommendmintime <= ?"
        params.append(max_min_hours)

    sql += " ORDER BY price ASC LIMIT ?"
    params.append(limit)

    with get_db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


def query_attraction_by_name(name_keyword: str, city: Optional[str] = None) -> list[dict]:
    """按名称关键词搜索景点，用于用户指定特定景点的场景。"""
    sql = """
        SELECT id, name, type, price,
               recommendmintime AS min_hours, recommendmaxtime AS max_hours,
               opentime, endtime, city, lat, lon
        FROM attractions
        WHERE name LIKE ?
    """
    params: list = [f"%{name_keyword}%"]

    if city:
        sql += " AND city = ?"
        params.append(city)

    sql += " LIMIT 5"

    with get_db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]
