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

from app.api import (
    assist,
    characters,
    entities,
    events,
    facts,
    history,
    lore,
    narrative,
    prompts,
    proposals,
    scenes,
    sim,
    templates,
    tutorial,
    usage,
    workbench,
    world,
    writer,
)
from app.config import APP_VERSION
from app.core.context_builder import ContextIsolationError
from app.core.llm_gateway import LLMStructuredOutputError
from app.core.state_manager import StateError
from app.services.errors import SecretLeakError, ServiceError
from app.services.runtime import Services, build_services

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
    # 启动自检顺序见 docs/05 §13.5：目录/清单失败拒绝启动；
    # Git 不可用只降级时光机，不影响其他功能。
    services.state.ensure_dirs()
    # 新克隆 / 手动清空 data/ 后自动恢复固定初始剧本，避免空目录无法引导。
    services.state.seed_initial_if_missing()
    services.state.ensure_manifest()
    services.repo.reload()
    services.history.ensure_repo()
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
    app.include_router(entities.router)
    app.include_router(facts.router)
    app.include_router(events.router)
    app.include_router(proposals.router)
    app.include_router(narrative.router)
    app.include_router(workbench.router)
    app.include_router(sim.router)
    app.include_router(characters.router)
    app.include_router(scenes.router)
    app.include_router(writer.router)
    app.include_router(usage.router)
    app.include_router(history.router)
    app.include_router(lore.router)
    app.include_router(templates.router)
    app.include_router(prompts.router)
    app.include_router(assist.router)
    app.include_router(tutorial.router)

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
        if isinstance(exc, SecretLeakError):
            return JSONResponse(
                status_code=exc.status_code,
                content={
                    "detail": str(exc),
                    "code": exc.code,
                    "candidates": exc.candidates,
                },
            )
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
