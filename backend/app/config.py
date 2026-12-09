"""环境变量与模型路由配置。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = BACKEND_DIR / "data"
FIXTURES_DIR = BACKEND_DIR / "fixtures"

# V2.0 数据/应用版本。manifest.json 与模板必须声明兼容版本。
APP_VERSION = "2.0.0"
SCHEMA_VERSION = "2.0.0"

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
    pricing_file: Path = BACKEND_DIR / "pricing.json"
    data_git_enabled: bool = True

    # V1.5 导入 / 导出 / Prompt 覆盖的安全阈值。
    template_zip_max_bytes: int = Field(
        default=50 * 1024 * 1024, ge=1024
    )
    template_zip_max_files: int = Field(default=500, ge=1)
    template_zip_max_uncompressed_bytes: int = Field(
        default=200 * 1024 * 1024, ge=1024
    )
    prompt_override_max_bytes: int = Field(default=64 * 1024, ge=1024)

    # 保留策略（§13.4）。
    snapshot_max_count: int = Field(default=10, ge=1)
    snapshot_max_age_days: int = Field(default=30, ge=1)
    backup_max_count: int = Field(default=5, ge=1)
    export_max_count: int = Field(default=20, ge=1)
    prompt_history_max_count: int = Field(default=20, ge=1)

    llm_structured_output_mode: StructuredOutputMode = "json_object"
    llm_api_max_retries: int = Field(default=2, ge=0, le=5)
    llm_backoff_seconds: float = Field(default=1.0, ge=0.0)
    request_timeout_seconds: float = Field(default=120.0, gt=0.0)
    # V1.7 M19：单角色上下文字数/token 总预算。
    character_context_budget: int = Field(default=12000, ge=500, le=200000)
    # V1.7 M20：单场内同一角色小星级自然提升上限。
    max_stage_gain_per_scene: int = Field(default=1, ge=0, le=10)
    # V2.0 M21：分级世界模拟预算与批次大小。
    timeskip_max_calls: int = Field(default=24, ge=1, le=200)
    timeskip_max_cost_usd: float | None = Field(default=None, gt=0.0)
    sim_batch_size: int = Field(default=6, ge=1, le=20)
    sim_faction_batch_size: int = Field(default=4, ge=1, le=20)
    # V2.0 M24：AI 设定批量导入预算与分块大小。
    import_max_calls: int = Field(default=12, ge=1, le=100)
    import_chunk_chars: int = Field(default=4000, ge=500, le=12000)

    @field_validator("data_dir", "pricing_file")
    @classmethod
    def _resolve_path(cls, value: Path) -> Path:
        if value.is_absolute():
            return value
        return (BACKEND_DIR / value).resolve()

    @property
    def templates_dir(self) -> Path:
        return self.data_dir / "templates"

    @property
    def prompt_override_dir(self) -> Path:
        return self.data_dir / "prompts"

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def imports_dir(self) -> Path:
        return self.data_dir / "imports"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    # 必填模型名由 .env / 进程环境提供，mypy 无法感知 BaseSettings 的运行时注入。
    return Settings()  # type: ignore[call-arg]
