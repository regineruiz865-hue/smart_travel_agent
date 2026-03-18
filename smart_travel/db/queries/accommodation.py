"""
db/queries/accommodation.py — 住宿数据查询

覆盖 accommodations 表。
featurehoteltype 枚举值（来自 Schema 说明）：
    24小时前台、动人夜景、酒店公寓、免费停车、民宿、机器人服务 等
"""
from typing import Optional

from smart_travel.db.connection import get_db


def query_hotels(
    city: str,
    max_price: Optional[int] = None,
    feature: Optional[str] = None,
    min_beds: Optional[int] = None,
    limit: int = 10,
) -> list[dict]:
    """
    查询指定城市的住宿，支持价格、特色、床位数过滤。

    Args:
        city:      城市名，精确匹配（如"北京"）
        max_price: 最高价格（含），None 表示不限
        feature:   酒店特色关键词，模糊匹配 featurehoteltype 字段
        min_beds:  最少床位数，None 表示不限
        limit:     返回条数上限
    """
    sql = """
        SELECT
            id,
            name,
            hotelname_en,
            featurehoteltype AS feature,
            price,
            numbed           AS num_beds,
            city,
            lat,
            lon
        FROM accommodations
        WHERE city = ?
    """
    params: list = [city]

    if max_price is not None:
        sql += " AND price <= ?"
        params.append(max_price)

    if feature is not None:
        sql += " AND featurehoteltype LIKE ?"
        params.append(f"%{feature}%")

    if min_beds is not None:
        sql += " AND numbed >= ?"
        params.append(min_beds)

    sql += " ORDER BY price ASC LIMIT ?"
    params.append(limit)

    with get_db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]
