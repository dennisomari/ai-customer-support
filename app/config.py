from functools import cached_property

from dotenv import load_dotenv
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

load_dotenv()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    google_refresh_token: SecretStr = SecretStr("")
    database_url: SecretStr = SecretStr("")
    anthropic_api_key: SecretStr = SecretStr("")
    classifier_model: str = "anthropic:claude-haiku-5-5"
    agent_model: str = "anthropic:claude-sonnet-5-5"
    poll_interval_seconds: int = 60
    dashboard_username: str = "admin"
    dashboard_password: SecretStr = SecretStr("")

    @cached_property
    def database_dsn(self) -> str:
        value = self.database_url.get_secret_value()
        if not value:
            raise RuntimeError("DATABASE_URL is required for database operations.")
        return value

    def require_google_credentials(self) -> tuple[str, str, str]:
        values = (
            self.google_client_id,
            self.google_client_secret.get_secret_value(),
            self.google_refresh_token.get_secret_value(),
        )
        if not all(values):
            raise RuntimeError(
                "Set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, and GOOGLE_REFRESH_TOKEN in .env."
            )
        return values


settings = Settings()
