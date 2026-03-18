"""
tests/run_standalone.py — 无依赖独立测试运行器

在没有 pytest / langchain 的环境中验证核心逻辑。
只依赖 Python 标准库（sqlite3、math、unittest）。

运行方式：
    python tests/run_standalone.py
"""
import sys
import math
import sqlite3
import unittest
from contextlib import contextmanager

# ─────────────────────────────────────────────────────────────────────────────
# 1. 内联建表 + 测试数据（不依赖项目模块，直接在此文件定义）
# ─────────────────────────────────────────────────────────────────────────────

DDL = """
CREATE TABLE flights (
    flightid TEXT, [from] TEXT, [to] TEXT,
    begintime TEXT, endtime TEXT, duration REAL, cost REAL
);
CREATE TABLE trains (
    trainid TEXT, traintype TEXT, [from] TEXT, [to] TEXT,
    begintime TEXT, endtime TEXT, duration REAL, cost REAL,
    from_city TEXT, to_city TEXT
);
CREATE TABLE accommodations (
    id INTEGER PRIMARY KEY, name TEXT, hotelname_en TEXT,
    featurehoteltype TEXT, lat REAL, lon REAL, price INTEGER, numbed INTEGER, city TEXT
);
CREATE TABLE attractions (
    id INTEGER PRIMARY KEY, name TEXT, type TEXT, lat REAL, lon REAL,
    opentime TEXT, endtime TEXT, price REAL,
    recommendmintime REAL, recommendmaxtime REAL, city TEXT
);
CREATE TABLE restaurants (
    id INTEGER PRIMARY KEY, name TEXT, lat REAL, lon REAL, price REAL,
    cuisine TEXT, opentime TEXT, endtime TEXT, recommendedfood TEXT, city TEXT
);
CREATE TABLE poi (name TEXT, city TEXT, lat REAL, lon REAL);
CREATE TABLE subway_stations (
    city TEXT, line_name TEXT, station_name TEXT, lat REAL, lon REAL, sequence INTEGER
);
"""

SEED = """
INSERT INTO flights VALUES
  ('CA1001','上海浦东国际机场','北京首都国际机场','07:00','09:20',2.33,680.0),
  ('MU2002','上海浦东国际机场','北京首都国际机场','10:30','12:50',2.33,520.0),
  ('CA3003','上海浦东国际机场','广州白云国际机场','08:00','10:00',2.0, 430.0);

INSERT INTO trains VALUES
  ('G101','高铁','上海虹桥站','北京南站','09:00','13:30',4.5, 553.0,'上海','北京'),
  ('G103','高铁','上海虹桥站','北京南站','14:00','18:28',4.47,553.0,'上海','北京'),
  ('D305','动车','上海虹桥站','北京南站','08:30','16:00',7.5, 290.0,'上海','北京');

INSERT INTO accommodations VALUES
  (1,'北京如家','Home Inn','24小时前台,免费停车',39.9042,116.4074,199,2,'北京'),
  (2,'北京民宿', 'B&B',    '动人夜景,民宿',      40.0,   116.33, 380,1,'北京'),
  (3,'北京大酒店','Luxury', '机器人服务',          39.9087,116.4569,890,2,'北京'),
  (4,'广州如家','Home GZ', '免费停车',             23.1291,113.2644,179,2,'广州');

INSERT INTO attractions VALUES
  (1,'故宫博物院','历史古迹',39.9163,116.3972,'08:30','17:00',60.0, 3.0,5.0,'北京'),
  (2,'天坛公园',  '历史古迹',39.8822,116.4066,'06:00','22:00',15.0, 2.0,3.0,'北京'),
  (3,'王府井',    '商业街区',39.9140,116.4108,'10:00','22:00', 0.0, 1.5,3.0,'北京'),
  (4,'颐和园',    '人文景观',40.0003,116.2755,'06:30','20:00',30.0, 3.0,5.0,'北京'),
  (5,'广州塔',    '人文景观',23.1066,113.3244,'09:00','23:00',120.0,2.0,3.0,'广州');

INSERT INTO restaurants VALUES
  (1,'全聚德',   39.910,116.390,188.0,'北京菜','11:00','21:30','烤鸭','北京'),
  (2,'海底捞',   39.914,116.410,120.0,'川菜',  '10:00','05:00','火锅','北京'),
  (3,'庆丰包子', 39.908,116.398, 35.0,'北京菜','06:00','22:00','包子','北京'),
  (4,'广州酒家', 23.127,113.265, 95.0,'粤菜',  '07:00','22:00','虾饺','广州');

INSERT INTO poi VALUES ('天安门','北京',39.9054,116.3976),('三里屯','北京',39.9376,116.4542);
INSERT INTO subway_stations VALUES
  ('北京','北京1号线','天安门东',39.9054,116.4053,6),
  ('北京','北京1号线','王府井',  39.9140,116.4175,7),
  ('北京','北京4号线','西单',    39.9070,116.3673,14),
  ('广州','广州3号线','珠江新城',23.1197,113.3258,5);
"""


def make_db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(DDL)
    conn.executescript(SEED)
    return conn


# ─────────────────────────────────────────────────────────────────────────────
# 2. 内联实现（从项目模块复制核心逻辑，隔离外部依赖）
# ─────────────────────────────────────────────────────────────────────────────

DB = make_db()  # 共用一个内存DB（测试间互不影响，只读）


@contextmanager
def _get_db():
    yield DB


def haversine_km(lat1, lon1, lat2, lon2):
    R = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = math.sin(d_lat/2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lon/2)**2
    return R * 2 * math.asin(math.sqrt(a))


def add_distance(items, ref_lat, ref_lon):
    for item in items:
        item["dist_km"] = round(haversine_km(ref_lat, ref_lon, item["lat"], item["lon"]), 2)
    return sorted(items, key=lambda x: x["dist_km"])


def query_flights(from_kw, to_kw, max_cost=None, limit=10):
    sql = "SELECT flightid AS id,'flight' AS type,[from] AS origin,[to] AS destination,begintime,endtime,duration,cost FROM flights WHERE [from] LIKE ? AND [to] LIKE ?"
    params = [f"%{from_kw}%", f"%{to_kw}%"]
    if max_cost is not None:
        sql += " AND cost<=?"; params.append(max_cost)
    sql += f" ORDER BY cost ASC LIMIT {limit}"
    with _get_db() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def query_trains(from_city, to_city, train_type=None, max_cost=None, limit=10):
    sql = "SELECT trainid AS id,'train' AS type,traintype,[from] AS origin,[to] AS destination,from_city,to_city,begintime,endtime,duration,cost FROM trains WHERE from_city=? AND to_city=?"
    params = [from_city, to_city]
    if train_type:
        sql += " AND traintype=?"; params.append(train_type)
    if max_cost is not None:
        sql += " AND cost<=?"; params.append(max_cost)
    sql += f" ORDER BY cost ASC LIMIT {limit}"
    with _get_db() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def query_hotels(city, max_price=None, feature=None, limit=10):
    sql = "SELECT id,name,featurehoteltype AS feature,price,numbed AS num_beds,city,lat,lon FROM accommodations WHERE city=?"
    params = [city]
    if max_price is not None:
        sql += " AND price<=?"; params.append(max_price)
    if feature:
        sql += " AND featurehoteltype LIKE ?"; params.append(f"%{feature}%")
    sql += f" ORDER BY price ASC LIMIT {limit}"
    with _get_db() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def query_attractions(city, type_kw=None, max_price=None, max_min_hours=None, limit=10):
    sql = "SELECT id,name,type,price,recommendmintime AS min_hours,recommendmaxtime AS max_hours,opentime,endtime,city,lat,lon FROM attractions WHERE city=?"
    params = [city]
    if type_kw:
        sql += " AND type LIKE ?"; params.append(f"%{type_kw}%")
    if max_price is not None:
        sql += " AND price<=?"; params.append(max_price)
    if max_min_hours is not None:
        sql += " AND recommendmintime<=?"; params.append(max_min_hours)
    sql += f" ORDER BY price ASC LIMIT {limit}"
    with _get_db() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def query_restaurants(city, cuisine=None, max_price=None, open_at=None, limit=10):
    sql = "SELECT id,name,cuisine,price,opentime,endtime,recommendedfood,city,lat,lon FROM restaurants WHERE city=?"
    params = [city]
    if cuisine:
        sql += " AND cuisine LIKE ?"; params.append(f"%{cuisine}%")
    if max_price is not None:
        sql += " AND price<=?"; params.append(max_price)
    if open_at:
        sql += " AND opentime<=? AND endtime>=?"; params.extend([open_at, open_at])
    sql += f" ORDER BY price ASC LIMIT {limit}"
    with _get_db() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def query_nearby_subway(lat, lon, city, top_k=3):
    with _get_db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM subway_stations WHERE city=?", [city]).fetchall()]
    return add_distance(rows, lat, lon)[:top_k]


# ─────────────────────────────────────────────────────────────────────────────
# 3. 测试用例
# ─────────────────────────────────────────────────────────────────────────────

class TestFlights(unittest.TestCase):
    def test_basic_route(self):
        r = query_flights("上海", "北京")
        self.assertEqual(len(r), 2)

    def test_sorted_by_cost(self):
        r = query_flights("上海", "北京")
        costs = [x["cost"] for x in r]
        self.assertEqual(costs, sorted(costs))

    def test_max_cost_filter(self):
        r = query_flights("上海", "北京", max_cost=600)
        self.assertTrue(all(x["cost"] <= 600 for x in r))
        self.assertEqual(len(r), 1)

    def test_no_result(self):
        self.assertEqual(query_flights("深圳", "拉萨"), [])

    def test_has_required_fields(self):
        r = query_flights("上海", "北京")
        for field in ("id", "type", "origin", "destination", "cost", "duration"):
            self.assertIn(field, r[0])


class TestTrains(unittest.TestCase):
    def test_basic_route(self):
        r = query_trains("上海", "北京")
        self.assertEqual(len(r), 3)

    def test_type_filter(self):
        r = query_trains("上海", "北京", train_type="高铁")
        self.assertEqual(len(r), 2)
        self.assertTrue(all(x["traintype"] == "高铁" for x in r))

    def test_max_cost_filter(self):
        r = query_trains("上海", "北京", max_cost=400)
        self.assertTrue(all(x["cost"] <= 400 for x in r))

    def test_sorted_by_cost(self):
        r = query_trains("上海", "北京")
        costs = [x["cost"] for x in r]
        self.assertEqual(costs, sorted(costs))


class TestTransportMerge(unittest.TestCase):
    """模拟 search_transport 工具的合并逻辑"""

    def _search(self, from_city, to_city, prefer="any", max_cost=None, limit=8):
        results = []
        if prefer in ("flight", "any"):
            results += query_flights(from_city, to_city, max_cost, limit)
        if prefer in ("train", "any"):
            results += query_trains(from_city, to_city, max_cost=max_cost, limit=limit)
        results.sort(key=lambda x: x["cost"])
        return results[:limit]

    def test_any_has_both_types(self):
        r = self._search("上海", "北京")
        types = {x["type"] for x in r}
        self.assertIn("flight", types)
        self.assertIn("train", types)

    def test_merged_sorted(self):
        r = self._search("上海", "北京")
        costs = [x["cost"] for x in r]
        self.assertEqual(costs, sorted(costs))

    def test_flight_only(self):
        r = self._search("上海", "北京", prefer="flight")
        self.assertTrue(all(x["type"] == "flight" for x in r))

    def test_train_only(self):
        r = self._search("上海", "北京", prefer="train")
        self.assertTrue(all(x["type"] == "train" for x in r))

    def test_limit(self):
        r = self._search("上海", "北京", limit=2)
        self.assertLessEqual(len(r), 2)


class TestHotels(unittest.TestCase):
    def test_city_filter(self):
        r = query_hotels("北京")
        self.assertEqual(len(r), 3)
        self.assertTrue(all(x["city"] == "北京" for x in r))

    def test_price_filter(self):
        r = query_hotels("北京", max_price=400)
        self.assertTrue(all(x["price"] <= 400 for x in r))
        self.assertEqual(len(r), 2)

    def test_feature_fuzzy(self):
        r = query_hotels("北京", feature="停车")
        self.assertEqual(len(r), 1)

    def test_sorted_by_price(self):
        r = query_hotels("北京")
        prices = [x["price"] for x in r]
        self.assertEqual(prices, sorted(prices))

    def test_has_coordinates(self):
        r = query_hotels("北京")
        self.assertIn("lat", r[0])
        self.assertIn("lon", r[0])

    def test_wrong_city_empty(self):
        self.assertEqual(query_hotels("成都"), [])


class TestAttractions(unittest.TestCase):
    def test_city_filter(self):
        r = query_attractions("北京")
        self.assertEqual(len(r), 4)

    def test_type_filter(self):
        r = query_attractions("北京", type_kw="历史")
        self.assertTrue(all("历史" in x["type"] for x in r))

    def test_free_only(self):
        r = query_attractions("北京", max_price=0)
        self.assertTrue(all(x["price"] == 0 for x in r))

    def test_available_hours(self):
        r = query_attractions("北京", max_min_hours=2.0)
        self.assertTrue(all(x["min_hours"] <= 2.0 for x in r))

    def test_multi_type_or(self):
        """模拟 search_attractions 的多类型 OR 逻辑"""
        seen, results = set(), []
        for kw in ["历史古迹", "商业街区"]:
            for row in query_attractions("北京", type_kw=kw):
                if row["id"] not in seen:
                    seen.add(row["id"])
                    results.append(row)
        self.assertEqual(len(results), 3)  # 历史2 + 商业1，无重复

    def test_sorted_by_price(self):
        r = query_attractions("北京")
        prices = [x["price"] for x in r]
        self.assertEqual(prices, sorted(prices))


class TestRestaurants(unittest.TestCase):
    def test_city_filter(self):
        r = query_restaurants("北京")
        self.assertEqual(len(r), 3)

    def test_cuisine_filter(self):
        r = query_restaurants("北京", cuisine="川菜")
        self.assertEqual(len(r), 1)

    def test_price_filter(self):
        r = query_restaurants("北京", max_price=50)
        self.assertTrue(all(x["price"] <= 50 for x in r))

    def test_open_at_breakfast(self):
        r = query_restaurants("北京", open_at="08:00")
        names = [x["name"] for x in r]
        self.assertIn("庆丰包子", names)

    def test_has_recommended_food(self):
        r = query_restaurants("广州")
        self.assertTrue(all("recommendedfood" in x for x in r))


class TestHaversine(unittest.TestCase):
    def test_same_point(self):
        self.assertAlmostEqual(haversine_km(39.9, 116.4, 39.9, 116.4), 0.0, places=5)

    def test_known_distance(self):
        # 北京到广州约 1900 km
        d = haversine_km(39.9, 116.4, 23.1, 113.3)
        self.assertGreater(d, 1800)
        self.assertLess(d, 2000)

    def test_symmetric(self):
        d1 = haversine_km(39.9, 116.4, 23.1, 113.3)
        d2 = haversine_km(23.1, 113.3, 39.9, 116.4)
        self.assertAlmostEqual(d1, d2, places=5)

    def test_short_distance(self):
        # 天安门到故宫约 0.8 km
        d = haversine_km(39.9054, 116.3976, 39.9163, 116.3972)
        self.assertGreater(d, 0.5)
        self.assertLess(d, 1.5)


class TestAddDistance(unittest.TestCase):
    def test_adds_field(self):
        items = [{"name": "A", "lat": 39.9163, "lon": 116.3972}]
        result = add_distance(items, 39.9054, 116.3976)
        self.assertIn("dist_km", result[0])

    def test_sorted(self):
        items = [
            {"name": "far",  "lat": 40.0,  "lon": 116.4},
            {"name": "near", "lat": 39.91, "lon": 116.40},
        ]
        result = add_distance(items, 39.9054, 116.3976)
        self.assertEqual(result[0]["name"], "near")

    def test_empty(self):
        self.assertEqual(add_distance([], 39.9, 116.4), [])

    def test_geo_sort_after_hotel_selected(self):
        """核心场景：酒店定了之后，按距离酒店远近排序景点"""
        hotel_lat, hotel_lon = 39.9042, 116.4074  # 北京如家
        attractions = query_attractions("北京")
        sorted_attrs = add_distance(attractions, hotel_lat, hotel_lon)
        dists = [x["dist_km"] for x in sorted_attrs]
        self.assertEqual(dists, sorted(dists))
        # 最近的景点应该在 5km 以内（北京市区）
        self.assertLess(dists[0], 5.0)


class TestNearbySubway(unittest.TestCase):
    def test_top_k(self):
        r = query_nearby_subway(39.914, 116.411, "北京", top_k=2)
        self.assertEqual(len(r), 2)

    def test_sorted_by_dist(self):
        r = query_nearby_subway(39.914, 116.411, "北京", top_k=3)
        dists = [x["dist_km"] for x in r]
        self.assertEqual(dists, sorted(dists))

    def test_city_scoped(self):
        r = query_nearby_subway(39.914, 116.411, "广州", top_k=3)
        self.assertTrue(all(x["city"] == "广州" for x in r))

    def test_has_required_fields(self):
        r = query_nearby_subway(39.914, 116.411, "北京", top_k=1)
        for field in ("station_name", "line_name", "dist_km"):
            self.assertIn(field, r[0])


# ─────────────────────────────────────────────────────────────────────────────
# 4. 运行
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
