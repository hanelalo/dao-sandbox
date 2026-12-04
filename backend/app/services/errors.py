"""服务层领域异常与 HTTP 状态码映射。"""

from __future__ import annotations


class ServiceError(RuntimeError):
    """服务层可预期的业务错误。"""

    status_code = 400


class ResourceNotFoundError(ServiceError):
    status_code = 404


class OperationConflictError(ServiceError):
    status_code = 409


class InvalidOperationError(ServiceError):
    status_code = 422
