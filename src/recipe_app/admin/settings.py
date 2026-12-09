"""What `recipe-app admin` reads from the environment (ADR-0028 rule 4)."""

import re
from pathlib import Path

from pydantic import Field, SecretStr, field_validator

from recipe_app.admin.access import Role, parse_roles
from recipe_app.infra.config import DatabaseSettings, parse_origin_keys
from recipe_app.infra.logs import LogFormat, LogLevel


class AdminSettings(DatabaseSettings):
    # The Access team, e.g. stovekin.cloudflareaccess.com: its keys sign the token.
    access_team_domain: str = Field(validation_alias="ACCESS_TEAM_DOMAIN")
    # The Access application's AUD tag: a token for another app is refused.
    access_audience: str = Field(validation_alias="ACCESS_AUDIENCE")
    # JSON object of email -> role. Not secret, but kept out of logs.
    admin_roles: SecretStr = Field(validation_alias="ADMIN_ROLES")
    # The admin Worker's key(s) (ADR-0028 rule 5, as ADR-0024 rule 2a): only
    # requests through admin.stovekin.app reach the app. Always required.
    origin_auth_keys: SecretStr = Field(validation_alias="ADMIN_ORIGIN_AUTH_KEYS")
    # 127.0.0.1 locally; the admin image sets 0.0.0.0 for Cloud Run.
    host: str = Field("127.0.0.1", min_length=1, validation_alias="ADMIN_HOST")
    # The built web/admin screens; the admin image sets it. Unset = API only.
    screens: Path | None = Field(None, validation_alias="ADMIN_SCREENS_DIR")
    # Where people open the admin; writes must come from pages served here.
    public_origin: str = Field(
        "https://admin.stovekin.app",
        pattern=r"^https?://[a-z0-9.-]+(:[0-9]+)?$",
        validation_alias="ADMIN_PUBLIC_ORIGIN",
    )
    port: int = Field(8080, ge=1, le=65535, validation_alias="PORT")
    log_level: LogLevel = Field("INFO", validation_alias="LOG_LEVEL")
    log_format: LogFormat = Field("json", validation_alias="LOG_FORMAT")
    # The recipe-publisher Cloud Run job the admin starts after a publish
    # request (projects/<p>/locations/<r>/jobs/<j>); unset in development.
    publisher_job: str | None = Field(
        None,
        pattern=r"^projects/[a-z0-9-]+/locations/[a-z0-9-]+/jobs/[a-z0-9-]+$",
        validation_alias="ADMIN_PUBLISHER_JOB",
    )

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

    @field_validator("origin_auth_keys")
    @classmethod
    def _check_origin_keys(cls, value: SecretStr) -> SecretStr:
        parse_origin_keys(value.get_secret_value().strip(), "ADMIN_ORIGIN_AUTH_KEYS")
        return value

    @property
    def origin_keys(self) -> tuple[bytes, ...]:
        return parse_origin_keys(
            self.origin_auth_keys.get_secret_value().strip(), "ADMIN_ORIGIN_AUTH_KEYS"
        )

    @property
    def roles(self) -> dict[str, Role]:
        return parse_roles(self.admin_roles.get_secret_value())
