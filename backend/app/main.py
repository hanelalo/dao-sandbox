"""FastAPI 应用入口：lifespan 管理 LLM 客户端、挂载全部 REST / SSE 路由。"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from openai import APIError
from pydantic import ValidationError

from app.api import characters, scenes, world, writer
from app.core.context_builder import ContextIsolationError
from app.core.llm_gateway import LLMStructuredOutputError
from app.core.state_manager import StateError
from app.services.errors import ServiceError
from app.services.runtime import Services, build_services

APP_VERSION = "1.0.0"

# 端口池 9000~9002：默认后端 9000、前端 9001，可用 start.sh 环境变量覆盖。
ALLOWED_ORIGINS = [
    f"http://{host}:{port}"
    for host in ("localhost", "127.0.0.1")
    for port in (9000, 9001, 9002)
]

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    services: Services = build_services()
    app.state.services = services
    try:
        yield
    finally:
        await services.gateway.aclose()


def _error_response(
    status_code: int,
    detail: str,
) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"detail": detail})


def create_app() -> FastAPI:
    app = FastAPI(
        title="DaoSandbox API",
        version=APP_VERSION,
        description="天道沙盒：本地多 Agent 故事推演引擎",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(world.router)
    app.include_router(characters.router)
    app.include_router(scenes.router)
    app.include_router(writer.router)

    @app.get("/api/health", tags=["system"])
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "dao-sandbox", "version": APP_VERSION}

    _register_error_handlers(app)
    return app


def _register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ServiceError)
    async def service_error(
        request: Request,
        exc: ServiceError,
    ) -> JSONResponse:
        del request
        return _error_response(exc.status_code, str(exc))

    @app.exception_handler(FileNotFoundError)
    async def file_not_found(
        request: Request,
        exc: FileNotFoundError,
    ) -> JSONResponse:
        del request
        return _error_response(404, str(exc))

    @app.exception_handler(FileExistsError)
    async def file_exists(
        request: Request,
        exc: FileExistsError,
    ) -> JSONResponse:
        del request
        return _error_response(409, str(exc))

    @app.exception_handler(ValidationError)
    async def validation_error(
        request: Request,
        exc: ValidationError,
    ) -> JSONResponse:
        del request
        return _error_response(422, f"数据校验失败：{exc}")

    @app.exception_handler(StateError)
    async def state_error(
        request: Request,
        exc: StateError,
    ) -> JSONResponse:
        logger.exception("存档状态错误：%s", request.url.path)
        return _error_response(500, "存档状态错误，请检查本地 JSON 文件")

    @app.exception_handler(ContextIsolationError)
    async def isolation_error(
        request: Request,
        exc: ContextIsolationError,
    ) -> JSONResponse:
        logger.exception("信息隔离拦截：%s", request.url.path)
        return _error_response(500, "信息隔离安检拦截，本轮未落盘")

    @app.exception_handler(LLMStructuredOutputError)
    async def structured_output_error(
        request: Request,
        exc: LLMStructuredOutputError,
    ) -> JSONResponse:
        logger.exception("LLM 结构化输出失败：%s", request.url.path)
        return _error_response(502, f"LLM 结构化输出校验失败：{exc}")

    @app.exception_handler(APIError)
    async def api_error(
        request: Request,
        exc: APIError,
    ) -> JSONResponse:
        logger.exception("LLM 调用失败：%s", request.url.path)
        return _error_response(502, f"LLM 调用失败：{type(exc).__name__}")

    @app.exception_handler(RuntimeError)
    async def runtime_error(
        request: Request,
        exc: RuntimeError,
    ) -> JSONResponse:
        logger.exception("运行期错误：%s", request.url.path)
        return _error_response(500, str(exc) or "运行期错误")


app = create_app()
