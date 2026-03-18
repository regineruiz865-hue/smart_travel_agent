"""db/queries — 原子数据查询函数，每个模块对应一张或一组相关表。"""
from .transport import query_flights, query_trains
from .accommodation import query_hotels
from .attraction import query_attractions, query_attraction_by_name
from .restaurant import query_restaurants
from .geo import haversine_km, add_distance, query_poi, query_nearby_subway, query_subway_line

__all__ = [
    "query_flights", "query_trains",
    "query_hotels",
    "query_attractions", "query_attraction_by_name",
    "query_restaurants",
    "haversine_km", "add_distance", "query_poi", "query_nearby_subway", "query_subway_line",
]
