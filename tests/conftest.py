"""
tests/conftest.py — 测试夹具

核心设计：使用内存 SQLite 数据库（:memory:）运行所有工具层测试。
好处：
  - 零外部依赖，CI 环境无需挂载真实数据库文件
  - 每个测试函数得到独立的干净数据库，无状态污染
  - 速度极快（毫秒级）

实现方式：
  用 monkeypatch 替换 get_db 上下文管理器，让它返回预置了测试数据的内存连接。
"""
import sqlite3
from contextlib import contextmanager

import pytest


# ── 建表 + 插入测试数据 ──────────────────────────────────────────────────────

DDL = """
CREATE TABLE IF NOT EXISTS flights (
    flightid  TEXT PRIMARY KEY,
    [from]    TEXT,
    [to]      TEXT,
    begintime TEXT,
    endtime   TEXT,
    duration  REAL,
    cost      REAL
);

CREATE TABLE IF NOT EXISTS trains (
    trainid   TEXT PRIMARY KEY,
    traintype TEXT,
    [from]    TEXT,
    [to]      TEXT,
    begintime TEXT,
    endtime   TEXT,
    duration  REAL,
    cost      REAL,
    from_city TEXT,
    to_city   TEXT
);

CREATE TABLE IF NOT EXISTS accommodations (
    id               INTEGER PRIMARY KEY,
    name             TEXT,
    hotelname_en     TEXT,
    featurehoteltype TEXT,
    lat              REAL,
    lon              REAL,
    price            INTEGER,
    numbed           INTEGER,
    city             TEXT
);

CREATE TABLE IF NOT EXISTS attractions (
    id               INTEGER PRIMARY KEY,
    name             TEXT,
    type             TEXT,
    lat              REAL,
    lon              REAL,
    opentime         TEXT,
    endtime          TEXT,
    price            REAL,
    recommendmintime REAL,
    recommendmaxtime REAL,
    city             TEXT
);

CREATE TABLE IF NOT EXISTS restaurants (
    id              INTEGER PRIMARY KEY,
    name            TEXT,
    lat             REAL,
    lon             REAL,
    price           REAL,
    cuisine         TEXT,
    opentime        TEXT,
    endtime         TEXT,
    recommendedfood TEXT,
    city            TEXT
);

CREATE TABLE IF NOT EXISTS poi (
    name TEXT,
    city TEXT,
    lat  REAL,
    lon  REAL
);

CREATE TABLE IF NOT EXISTS subway_stations (
    city         TEXT,
    line_name    TEXT,
    station_name TEXT,
    lat          REAL,
    lon          REAL,
    sequence     INTEGER
);
"""

SEED_DATA = """
INSERT INTO flights VALUES
    ('CA1001', '上海浦东国际机场', '北京首都国际机场', '07:00', '09:20', 2.33, 680.0),
    ('MU2002', '上海浦东国际机场', '北京首都国际机场', '10:30', '12:50', 2.33, 520.0),
    ('CA3003', '上海浦东国际机场', '广州白云国际机场', '08:00', '10:00', 2.0,  430.0);

INSERT INTO trains VALUES
    ('G101',  '高铁', '上海虹桥站', '北京南站', '09:00', '13:30', 4.5,  553.0, '上海', '北京'),
    ('G103',  '高铁', '上海虹桥站', '北京南站', '14:00', '18:28', 4.47, 553.0, '上海', '北京'),
    ('D305',  '动车', '上海虹桥站', '北京南站', '08:30', '16:00', 7.5,  290.0, '上海', '北京'),
    ('G1201', '高铁', '上海虹桥站', '广州南站', '10:00', '15:30', 5.5,  862.0, '上海', '广州');

INSERT INTO accommodations VALUES
    (1, '北京如家快捷酒店', 'Home Inn Beijing', '24小时前台,免费停车', 39.9042, 116.4074, 199, 2, '北京'),
    (2, '北京长城景观民宿', 'Great Wall View B&B', '动人夜景,民宿',       40.0000, 116.3300, 380, 1, '北京'),
    (3, '北京国贸大酒店',   'China World Hotel',  '机器人服务,24小时前台', 39.9087, 116.4569, 890, 2, '北京'),
    (4, '广州如家商务酒店', 'Home Inn Guangzhou', '免费停车,24小时前台',   23.1291, 113.2644, 179, 2, '广州'),
    (5, '广州珠江夜景民宿', 'Pearl River View',   '动人夜景,民宿',         23.1000, 113.3000, 320, 1, '广州');

INSERT INTO attractions VALUES
    (1, '故宫博物院', '历史古迹', 39.9163, 116.3972, '08:30', '17:00', 60.0, 3.0, 5.0, '北京'),
    (2, '天坛公园',   '历史古迹', 39.8822, 116.4066, '06:00', '22:00', 15.0, 2.0, 3.0, '北京'),
    (3, '王府井',     '商业街区', 39.9140, 116.4108, '10:00', '22:00',  0.0, 1.5, 3.0, '北京'),
    (4, '颐和园',     '人文景观', 40.0003, 116.2755, '06:30', '20:00', 30.0, 3.0, 5.0, '北京'),
    (5, '广州塔',     '人文景观', 23.1066, 113.3244, '09:00', '23:00', 120.0, 2.0, 3.0, '广州'),
    (6, '陈家祠',     '历史古迹', 23.1279, 113.2408, '08:30', '17:30',  10.0, 1.5, 2.5, '广州');

INSERT INTO restaurants VALUES
    (1, '全聚德烤鸭',     39.9100, 116.3900, 188.0, '北京菜', '11:00', '21:30', '烤鸭,酱肘子',       '北京'),
    (2, '海底捞火锅王府井', 39.9140, 116.4100, 120.0, '川菜',   '10:00', '05:00', '鸳鸯锅,牛肉卷',   '北京'),
    (3, '庆丰包子铺',     39.9080, 116.3980,  35.0, '北京菜', '06:00', '22:00', '猪肉包,炒肝',       '北京'),
    (4, '广州酒家',       23.1270, 113.2650,  95.0, '粤菜',   '07:00', '22:00', '虾饺,叉烧包,肠粉', '广州'),
    (5, '陶陶居',         23.1290, 113.2430,  85.0, '粤菜',   '07:30', '21:30', '皮蛋瘦肉粥,马拉糕', '广州');

INSERT INTO poi VALUES
    ('天安门广场', '北京', 39.9054, 116.3976),
    ('三里屯',     '北京', 39.9376, 116.4542),
    ('珠江新城',   '广州', 23.1197, 113.3258);

INSERT INTO subway_stations VALUES
    ('北京', '北京1号线', '天安门东', 39.9054, 116.4053, 6),
    ('北京', '北京1号线', '王府井',   39.9140, 116.4175, 7),
    ('北京', '北京1号线', '东单',     39.9149, 116.4281, 8),
    ('北京', '北京4号线', '西单',     39.9070, 116.3673, 14),
    ('广州', '广州3号线', '珠江新城', 23.1197, 113.3258, 5),
    ('广州', '广州3号线', '体育西路', 23.1307, 113.3228, 4);
"""


def make_test_db() -> sqlite3.Connection:
    """创建并填充内存测试数据库，返回连接（调用方负责关闭）。"""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(DDL)
    conn.executescript(SEED_DATA)
    return conn


@pytest.fixture
def test_db():
    """每个测试函数独立的内存数据库连接。"""
    conn = make_test_db()
    yield conn
    conn.close()


@pytest.fixture(autouse=True)
def patch_get_db(monkeypatch, test_db):
    """
    自动 patch：把 db/connection.py 里的 get_db 替换为返回内存数据库的版本。
    autouse=True 表示每个测试函数自动应用，无需显式声明。

    patch 路径说明：
      - smart_travel.db.connection.get_db  — connection 模块自身（源头）
      - smart_travel.db.queries.transport  — 各 queries 模块直接 import 了 get_db，
        需要同时 patch 各模块命名空间里的引用。
    所有 queries 模块都通过 `from smart_travel.db.connection import get_db` 导入，
    Python 的 import 机制使得 patch connection 模块的 get_db 即可覆盖所有引用。
    """
    @contextmanager
    def _mock_get_db():
        yield test_db

    # patch 源头
    monkeypatch.setattr("smart_travel.db.connection.get_db", _mock_get_db)
    # patch 各 queries 模块中已绑定的 get_db 引用
    for module_path in [
        "smart_travel.db.queries.transport",
        "smart_travel.db.queries.accommodation",
        "smart_travel.db.queries.attraction",
        "smart_travel.db.queries.restaurant",
        "smart_travel.db.queries.geo",
    ]:
        monkeypatch.setattr(f"{module_path}.get_db", _mock_get_db)
