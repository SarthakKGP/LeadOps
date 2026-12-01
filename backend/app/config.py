from typing import Annotated

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )

    gemini_api_key: SecretStr | None = None
    gemini_model: str = Field("gemini-3.1-flash-lite", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$")
    gemini_timeout_seconds: Annotated[float, Field(gt=0, le=8)] = 8
    gemini_max_attempts: Annotated[int, Field(ge=1, le=2)] = 2
    dns_timeout_seconds: Annotated[float, Field(gt=0, le=2)] = 2
    website_timeout_seconds: Annotated[float, Field(gt=0, le=5)] = 5
    max_website_bytes: Annotated[int, Field(gt=0, le=65536)] = 65536
    max_json_bytes: Annotated[int, Field(gt=0, le=24576)] = 24576
    max_raw_text_chars: Annotated[int, Field(gt=0, le=4000)] = 4000
