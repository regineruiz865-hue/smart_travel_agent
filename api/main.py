"""
api/main.py — FastAPI 应用入口

职责：
  - 创建 FastAPI 实例，配置元数据（标题、版本、文档路径）
  - 注册所有路由
  - 注册全局异常处理器
  - 注册 lifespan（启动检查 + 关闭清理）
  - 配置 CORS（开发阶段放通所有来源）

启动方式：
  uvicorn api.main:app --reload --port 8000

生产方式：
  uvicorn api.main:app --host 0.0.0.0 --port 8000 --workers 1
  （LangGraph 图为模块级单例，不支持多进程共享 session，workers 保持 1）
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from smart_travel.api.exceptions import register_exception_handlers
from smart_travel.api.routes import chat, health, itinerary
from smart_travel.db.connection import check_connection
from smart_travel import __version__

# 统一日志格式
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


# ── Lifespan：启动检查 + 关闭清理 ─────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    应用生命周期管理。

    启动时：
      1. 检查数据库连接（7张表是否存在）
      2. 预热 LangGraph 图（import 时已编译，此处只做日志）

    关闭时：
      1. 关闭线程池（等待正在执行的 Agent 完成或超时）
    """
    # ── startup ──────────────────────────────────────────────────────────────
    logger.info("smart_travel v%s starting up…", __version__)

    try:
        check_connection()
        logger.info("database connection OK")
    except RuntimeError as e:
        logger.critical("database check FAILED: %s", e)
        logger.critical("服务将降级运行（DB 相关功能不可用）")

    # 触发 agent_app 编译（import graph.py 时已完成，这里仅验证）
    try:
        from smart_travel.agent.graph import agent_app  # noqa: F401
        logger.info("LangGraph agent compiled OK")
    except Exception as e:
        logger.critical("LangGraph compile FAILED: %s", e)

    logger.info("startup complete — listening for requests")
    yield

    # ── shutdown ─────────────────────────────────────────────────────────────
    logger.info("shutting down…")
    from smart_travel.api.routes.chat import _executor
    _executor.shutdown(wait=True, cancel_futures=False)
    logger.info("thread pool shut down")


# ── 应用实例 ──────────────────────────────────────────────────────────────────

app = FastAPI(
    title="智慧旅行 AI Agent",
    description=(
        "基于 LangGraph 的多工具 AI Agent，根据用户需求动态规划旅行行程。\n\n"
        "**核心接口：** `POST /chat` — SSE 流式对话，实时返回规划进度和最终行程单。"
    ),
    version=__version__,
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# ── CORS ──────────────────────────────────────────────────────────────────────
# 开发阶段放通所有来源；生产环境替换为具体域名
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── 异常处理器 ────────────────────────────────────────────────────────────────
register_exception_handlers(app)

# ── 路由注册 ──────────────────────────────────────────────────────────────────
app.include_router(health.router)
app.include_router(chat.router)
app.include_router(itinerary.router)


# ── 根路径 ────────────────────────────────────────────────────────────────────
@app.get("/", include_in_schema=False)
async def root() -> dict:
    return {
        "service": "smart_travel",
        "version": __version__,
        "docs": "/docs",
        "health": "/health",
    }
