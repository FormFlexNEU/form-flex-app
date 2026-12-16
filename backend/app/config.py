from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./formflex.db"

    auth_mode: Literal["dev", "firebase"] = "dev"
    firebase_project_id: str = ""

    data_source: Literal["mock", "replay", "live"] = "mock"
    # .jsonl of rep events, or a raw IMU .csv (then a baseline recording is needed to calibrate)
    replay_path: str = "fixtures/replay_sample.jsonl"
    replay_baseline_path: str = "fixtures/real/P01_baseline.csv"

    ai_enabled: bool = False
    llm_provider: Literal["openai", "anthropic", "none"] = "openai"
    llm_model: str = "gpt-5.4-mini"
    openai_api_key: str = ""
    anthropic_api_key: str = ""

    # PT Copilot (COPILOT_SPEC.md). COPILOT_ENABLED=false hides the panel and rejects requests.
    copilot_enabled: bool = True
    copilot_max_steps: int = 10
    copilot_max_tool_calls: int = 6
    copilot_timeout_s: int = 30
    copilot_rate_limit: int = 20  # queries per PT per window
    copilot_rate_window_s: int = 600
    # Secret for pseudonymous patient tokens (PAT-XXXX). Empty -> random per process.
    copilot_token_secret: str = ""

    cors_origins: str = "http://localhost:3000,http://localhost:8081"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
