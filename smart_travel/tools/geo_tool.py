"""
tools/geo_tool.py — 地理计算工具

提供两个工具：
  1. sort_by_distance   — 给任意 POI 列表按距参考点远近排序
  2. find_nearby_subway — 查询距给定坐标最近的地铁站

这两个工具在行程规划中的作用：
  - 酒店确定后，用 sort_by_distance 对候选景点/餐厅排序，
    减少用户在景点间的移动距离，让行程更紧凑合理。
  - find_nearby_subway 帮助用户了解住宿周边的公共交通情况。
"""
from langchain_core.tools import tool

from smart_travel.db.queries.geo import add_distance, query_nearby_subway


@tool
def sort_by_distance(
    items: list[dict],
    ref_lat: float,
    ref_lon: float,
) -> list[dict]:
    """将 POI 列表（景点/餐厅/酒店）按距参考坐标的距离升序排序。

    通常在选定酒店后调用，以酒店坐标为参考点，对当天的候选景点和餐厅排序，
    使行程路线更紧凑，减少不必要的往返。

    Args:
        items:   带 lat/lon 字段的字典列表（search_attractions 或 search_restaurants 的返回值）
        ref_lat: 参考点纬度（通常是酒店的 lat 字段）
        ref_lon: 参考点经度（通常是酒店的 lon 字段）

    Returns:
        原列表追加 dist_km 字段后，按 dist_km 升序排列的新列表。
    """
    if not items:
        return []
    return add_distance(items, ref_lat=ref_lat, ref_lon=ref_lon)


@tool
def find_nearby_subway(
    lat: float,
    lon: float,
    city: str,
    top_k: int = 3,
) -> list[dict]:
    """查找距给定坐标最近的地铁站。

    Args:
        lat:   查询中心点纬度
        lon:   查询中心点经度
        city:  城市名（用于限定查询范围，避免跨城市误匹配）
        top_k: 返回最近的 K 个站点，默认 3

    Returns:
        字典列表，每条包含：city, line_name, station_name,
        lat, lon, sequence, dist_km。按 dist_km 升序排列。
    """
    return query_nearby_subway(lat=lat, lon=lon, city=city, top_k=top_k)
