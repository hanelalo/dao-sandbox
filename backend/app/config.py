"""环境变量与模型路由配置。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = BACKEND_DIR / "data"

StructuredOutputMode = Literal["json_object", "json_schema"]


class Settings(BaseSettings):
    """从 backend/.env 或进程环境读取配置。"""

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    # 不硬编码具体模型名；缺少 STRONG_MODEL / FAST_MODEL 时启动即校验失败。
    strong_model: str = Field(min_length=1)
    fast_model: str = Field(min_length=1)

    data_dir: Path = DEFAULT_DATA_DIR

    llm_structured_output_mode: StructuredOutputMode = "json_object"
    llm_api_max_retries: int = Field(default=2, ge=0, le=5)
    llm_backoff_seconds: float = Field(default=1.0, ge=0.0)
    request_timeout_seconds: float = Field(default=120.0, gt=0.0)

    @field_validator("data_dir")
    @classmethod
    def _resolve_data_dir(cls, value: Path) -> Path:
        if value.is_absolute():
            return value
        return (BACKEND_DIR / value).resolve()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    # 必填模型名由 .env / 进程环境提供，mypy 无法感知 BaseSettings 的运行时注入。
    return Settings()  # type: ignore[call-arg]
