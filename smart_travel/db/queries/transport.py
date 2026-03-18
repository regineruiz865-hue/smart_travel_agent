"""
db/queries/transport.py — 交通数据查询

覆盖 flights 表和 trains 表。
此层只做数据检索，不做业务筛选（如"哪个更划算"由 tools 层决定）。
"""
from typing import Optional

from smart_travel.db.connection import get_db


def query_flights(
    from_keyword: str,
    to_keyword: str,
    max_cost: Optional[float] = None,
    limit: int = 10,
) -> list[dict]:
    """
    按出发/到达机场关键词查询航班。

    注意：flights 表的 from/to 存储的是机场全名（如"上海浦东国际机场"），
    因此使用 LIKE '%关键词%' 模糊匹配城市名。
    """
    sql = """
        SELECT
            flightid  AS id,
            'flight'  AS type,
            [from]    AS origin,
            [to]      AS destination,
            begintime,
            endtime,
            duration,
            cost
        FROM flights
        WHERE [from] LIKE ?
          AND [to]   LIKE ?
    """
    params: list = [f"%{from_keyword}%", f"%{to_keyword}%"]

    if max_cost is not None:
        sql += " AND cost <= ?"
        params.append(max_cost)

    sql += " ORDER BY cost ASC LIMIT ?"
    params.append(limit)

    with get_db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


def query_trains(
    from_city: str,
    to_city: str,
    train_type: Optional[str] = None,
    max_cost: Optional[float] = None,
    limit: int = 10,
) -> list[dict]:
    """
    按出发/到达城市查询火车。

    trains 表有专用的 from_city / to_city 字段，精确匹配效率更高。
    train_type 可选值：高铁、动车、快速、特快。
    """
    sql = """
        SELECT
            trainid   AS id,
            'train'   AS type,
            traintype,
            [from]    AS origin,
            [to]      AS destination,
            from_city,
            to_city,
            begintime,
            endtime,
            duration,
            cost
        FROM trains
        WHERE from_city = ?
          AND to_city   = ?
    """
    params: list = [from_city, to_city]

    if train_type is not None:
        sql += " AND traintype = ?"
        params.append(train_type)

    if max_cost is not None:
        sql += " AND cost <= ?"
        params.append(max_cost)

    sql += " ORDER BY cost ASC LIMIT ?"
    params.append(limit)

    with get_db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]
