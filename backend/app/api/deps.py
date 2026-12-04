"""FastAPI 依赖：从 app.state 取出服务容器。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.services.runtime import Services


def get_services(request: Request) -> Services:
    services = getattr(request.app.state, "services", None)
    if not isinstance(services, Services):
        raise RuntimeError("服务容器尚未初始化；请通过 FastAPI lifespan 启动应用")
    return services


ServicesDep = Annotated[Services, Depends(get_services)]
