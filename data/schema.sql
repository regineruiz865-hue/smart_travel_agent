-- ============================================================
-- 智慧旅行数据库 DDL
-- 用途：版本控制用建表语句，与 travel_wisdom.db 保持同步
-- ============================================================

PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- ── 住宿 ──────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS accommodations (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT    NOT NULL,
    hotelname_en     TEXT,
    featurehoteltype TEXT,           -- 24小时前台 / 动人夜景 / 免费停车 / 民宿 等
    lat              REAL    NOT NULL,
    lon              REAL    NOT NULL,
    price            INTEGER NOT NULL,
    numbed           INTEGER NOT NULL DEFAULT 1,
    city             TEXT    NOT NULL
);

-- ── 景点 ──────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS attractions (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    name                TEXT    NOT NULL,
    type                TEXT    NOT NULL,  -- 游乐园 / 历史古迹 / 人文景观 / 商业街区 等
    lat                 REAL    NOT NULL,
    lon                 REAL    NOT NULL,
    opentime            TEXT    NOT NULL,  -- "09:00"
    endtime             TEXT    NOT NULL,  -- "18:00"
    price               REAL    NOT NULL DEFAULT 0,
    recommendmintime    REAL    NOT NULL DEFAULT 1,
    recommendmaxtime    REAL    NOT NULL DEFAULT 3,
    city                TEXT    NOT NULL
);

-- ── 航班 ──────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS flights (
    flightid  TEXT PRIMARY KEY,
    [from]    TEXT NOT NULL,
    [to]      TEXT NOT NULL,
    begintime TEXT NOT NULL,
    endtime   TEXT NOT NULL,
    duration  REAL NOT NULL,
    cost      REAL NOT NULL
);

-- ── POI ───────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS poi (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    city TEXT NOT NULL,
    lat  REAL NOT NULL,
    lon  REAL NOT NULL
);

-- ── 餐厅 ──────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS restaurants (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    lat             REAL NOT NULL,
    lon             REAL NOT NULL,
    price           REAL NOT NULL,
    cuisine         TEXT NOT NULL,  -- 东南亚菜 / 北京菜 / 西餐 / 川菜 等
    opentime        TEXT NOT NULL,
    endtime         TEXT NOT NULL,
    recommendedfood TEXT,
    city            TEXT NOT NULL
);

-- ── 地铁站 ────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS subway_stations (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    city         TEXT    NOT NULL,
    line_name    TEXT    NOT NULL,
    station_name TEXT    NOT NULL,
    lat          REAL    NOT NULL,
    lon          REAL    NOT NULL,
    sequence     INTEGER NOT NULL
);

-- ── 列车 ──────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS trains (
    trainid    TEXT PRIMARY KEY,
    traintype  TEXT NOT NULL,  -- 高铁 / 动车 / 快速 / 特快
    [from]     TEXT NOT NULL,
    [to]       TEXT NOT NULL,
    begintime  TEXT NOT NULL,
    endtime    TEXT NOT NULL,
    duration   REAL NOT NULL,
    cost       REAL NOT NULL,
    from_city  TEXT NOT NULL,
    to_city    TEXT NOT NULL
);

-- ── 索引 ──────────────────────────────────────────────────
CREATE INDEX IF NOT EXISTS idx_poi_name
    ON poi (name);

CREATE INDEX IF NOT EXISTS idx_subway_city
    ON subway_stations (city, station_name);

CREATE INDEX IF NOT EXISTS idx_train_route
    ON trains (from_city, to_city);

CREATE INDEX IF NOT EXISTS idx_accommodations_city
    ON accommodations (city, price);

CREATE INDEX IF NOT EXISTS idx_attractions_city
    ON attractions (city, type);

CREATE INDEX IF NOT EXISTS idx_restaurants_city
    ON restaurants (city, cuisine);
