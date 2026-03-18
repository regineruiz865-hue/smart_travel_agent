"""
db/queries/geo.py — 地理相关数据查询

覆盖 poi 表和 subway_stations 表，以及 Haversine 距离计算。
Haversine 公式放在此处（而非 tools 层）的理由：
    距离计算是纯数学，没有业务语义，属于"地理基础设施"。
    tools/geo_tool.py 直接调用此处的函数，不重复实现。
"""
import math
from typing import Optional

from smart_travel.db.connection import get_db


# ── 距离计算 ──────────────────────────────────────────────────────────────────

def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    计算地球表面两点间的大圆距离（单位：千米）。

    使用 Haversine 公式，适用于短距离（城市内景点间）误差极小。
    """
    R = 6371.0  # 地球平均半径（km）
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(d_lon / 2) ** 2
    )
    return R * 2 * math.asin(math.sqrt(a))


def add_distance(
    items: list[dict],
    ref_lat: float,
    ref_lon: float,
    lat_key: str = "lat",
    lon_key: str = "lon",
) -> list[dict]:
    """
    给 POI 列表中每个元素追加 dist_km 字段，按距离升序排序后返回。

    Args:
        items:   带 lat/lon 字段的字典列表
        ref_lat: 参考点纬度（通常是酒店坐标）
        ref_lon: 参考点经度
    """
    for item in items:
        item["dist_km"] = round(
            haversine_km(ref_lat, ref_lon, item[lat_key], item[lon_key]), 2
        )
    return sorted(items, key=lambda x: x["dist_km"])


# ── POI 查询 ──────────────────────────────────────────────────────────────────

def query_poi(city: str, name_keyword: Optional[str] = None, limit: int = 10) -> list[dict]:
    """查询城市内 POI，可按名称关键词过滤。"""
    sql = "SELECT name, city, lat, lon FROM poi WHERE city = ?"
    params: list = [city]

    if name_keyword:
        sql += " AND name LIKE ?"
        params.append(f"%{name_keyword}%")

    sql += f" LIMIT {limit}"

    with get_db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


# ── 地铁站查询 ────────────────────────────────────────────────────────────────

def query_nearby_subway(
    lat: float,
    lon: float,
    city: str,
    top_k: int = 3,
) -> list[dict]:
    """
    查找距离给定坐标最近的 K 个地铁站。

    策略：先把该城市所有站点拉出来（通常 < 500 条，可接受），
    在 Python 端做 Haversine 排序。避免在 SQLite 中做近似距离过滤
    （SQLite 没有原生地理空间索引）。
    """
    sql = """
        SELECT city, line_name, station_name, lat, lon, sequence
        FROM subway_stations
        WHERE city = ?
    """
    with get_db() as conn:
        rows = conn.execute(sql, [city]).fetchall()

    stations = [dict(row) for row in rows]
    ranked = add_distance(stations, lat, lon)
    return ranked[:top_k]


def query_subway_line(city: str, line_name: str) -> list[dict]:
    """查询某条地铁线路的所有站点，按 sequence 排序。"""
    sql = """
        SELECT city, line_name, station_name, lat, lon, sequence
        FROM subway_stations
        WHERE city = ? AND line_name LIKE ?
        ORDER BY sequence ASC
    """
    with get_db() as conn:
        rows = conn.execute(sql, [city, f"%{line_name}%"]).fetchall()
    return [dict(row) for row in rows]
