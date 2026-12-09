"""What `recipe-app admin` reads from the environment (ADR-0028 rule 4)."""

import re
from pathlib import Path

from pydantic import Field, SecretStr, field_validator

from recipe_app.admin.access import Role, parse_roles
from recipe_app.infra.config import DatabaseSettings
from recipe_app.infra.logs import LogFormat, LogLevel


class AdminSettings(DatabaseSettings):
    # The Access team, e.g. stovekin.cloudflareaccess.com: its keys sign the token.
    access_team_domain: str = Field(validation_alias="ACCESS_TEAM_DOMAIN")
    # The Access application's AUD tag: a token for another app is refused.
    access_audience: str = Field(validation_alias="ACCESS_AUDIENCE")
    # JSON object of email -> role. Not secret, but kept out of logs.
    admin_roles: SecretStr = Field(validation_alias="ADMIN_ROLES")
    # 127.0.0.1 locally; the admin image sets 0.0.0.0 for Cloud Run.
    host: str = Field("127.0.0.1", min_length=1, validation_alias="ADMIN_HOST")
    # The built web/admin screens; the admin image sets it. Unset = API only.
    screens: Path | None = Field(None, validation_alias="ADMIN_SCREENS_DIR")
    port: int = Field(8080, ge=1, le=65535, validation_alias="PORT")
    log_level: LogLevel = Field("INFO", validation_alias="LOG_LEVEL")
    log_format: LogFormat = Field("json", validation_alias="LOG_FORMAT")

    @field_validator("access_team_domain")
    @classmethod
    def _check_team(cls, value: str) -> str:
        if not re.fullmatch(r"[a-z0-9-]+\.cloudflareaccess\.com", value):
            raise ValueError(
                "ACCESS_TEAM_DOMAIN must look like <team>.cloudflareaccess.com"
            )
        return value

    @field_validator("access_audience")
    @classmethod
    def _check_audience(cls, value: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError("ACCESS_AUDIENCE must be the application's 64-hex AUD tag")
        return value

    @field_validator("admin_roles")
    @classmethod
    def _check_roles(cls, value: SecretStr) -> SecretStr:
        parse_roles(value.get_secret_value())  # its errors never echo an email
        return value

    @property
    def roles(self) -> dict[str, Role]:
        return parse_roles(self.admin_roles.get_secret_value())
