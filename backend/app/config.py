from typing import Annotated

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8-sig", extra="ignore", hide_input_in_errors=True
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
    max_external_id_chars: Annotated[int, Field(gt=0, le=128)] = 128
    database_url: SecretStr | None = None
    database_ssl_root_cert: str | None = None
    database_schema: str = Field("leadops", pattern=r"^leadops(?:_[a-z0-9]{1,48})?$")
    database_pool_max: Annotated[int, Field(ge=1, le=5)] = 3
    database_timeout_seconds: Annotated[float, Field(gt=0, le=10)] = 3
    max_csv_bytes: Annotated[int, Field(gt=0, le=524288)] = 524288
    max_csv_rows: Annotated[int, Field(ge=1, le=50)] = 50
    pipeline_concurrency: Annotated[int, Field(ge=1, le=4)] = 2
    enrichment_concurrency: Annotated[int, Field(ge=1, le=10)] = 2
    ingest_wait_seconds: Annotated[float, Field(gt=0, le=30)] = 30
    job_lease_seconds: Annotated[int, Field(ge=30, le=300)] = 60
    max_pending_leads: Annotated[int, Field(ge=1, le=500)] = 100
    max_batch_wait_seconds: Annotated[int, Field(ge=1, le=86400)] = 1800
    gemini_requests_per_minute: Annotated[int, Field(ge=1, le=240)] = 4
    gemini_input_tokens_per_minute: Annotated[int, Field(ge=1)] = 12000
    gemini_requests_per_day: Annotated[int, Field(ge=1)] = 40
    webhook_timeout_seconds: Annotated[float, Field(gt=0, le=10)] = 5
    webhook_requests_per_minute: Annotated[int, Field(ge=1, le=240)] = 10
    public_app_origin: str | None = None
    public_requests_per_minute_per_ip: Annotated[int, Field(ge=1, le=10000)] = 120
    public_requests_per_minute_global: Annotated[int, Field(ge=1, le=10000)] = 300
    public_mutations_per_minute_per_ip: Annotated[int, Field(ge=1, le=10000)] = 15
    public_mutations_per_minute_global: Annotated[int, Field(ge=1, le=10000)] = 60
