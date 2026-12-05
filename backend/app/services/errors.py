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


class HistoryError(ServiceError):
    """时光机操作失败；数据是否已落盘由具体错误决定。"""

    status_code = 500


class HistoryUnavailableError(HistoryError):
    """Git 不可用或未启用。"""

    status_code = 503


class TemplateError(ServiceError):
    """模板保存 / 导入 / 激活失败。"""

    status_code = 422


class ReadOnlyTemplateError(TemplateError):
    """内置模板只读。"""

    status_code = 403


class PromptValidationError(InvalidOperationError):
    """Prompt 覆盖保存前的校验失败。"""

