"""Runtime configuration from the environment (ADR-0013 rule 8).

Each command reads only the settings it needs: the API, `recipe-app db sync`
and the migrations share DATABASE_URL, and only the API needs the cursor keys.
A missing or invalid value raises ConfigError before anything starts
(ADR-0005 rule 7). Messages name the variable, never its value, and secrets are
SecretStr, so printing a settings object shows `**********`.
"""

import base64
import binascii
import json
import re
from pathlib import Path
from typing import Any, Self
from urllib.parse import urlsplit

from pydantic import (
    Field,
    PrivateAttr,
    SecretStr,
    ValidationError,
    ValidationInfo,
    field_validator,
)
from pydantic import model_validator as model_check
from pydantic_core import ErrorDetails
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from recipe_app.domain.cursor import SigningKeys
from recipe_app.infra.database import EngineLimits
from recipe_app.infra.logs import LogFormat, LogLevel
from recipe_app.infra.tracing import TracingSettings, redacted_endpoint

KEYS_VARIABLE = "CURSOR_SIGNING_KEYS"
ACTIVE_KID_VARIABLE = "CURSOR_ACTIVE_KID"
DATA_DIR_VARIABLE = "RECIPE_APP_DATA_DIR"
DEFAULT_DATA_DIR = Path("data")
DATABASE_URL_VARIABLE = "DATABASE_URL"
DATABASE_SCHEME = "postgresql+asyncpg"
DOCS_VARIABLE = "API_DOCS"
MEDIA_URL_VARIABLE = "RECIPE_APP_MEDIA_URL"
# The photo host (ADR-0021): Cloudflare R2 behind this name.
MEDIA_URL = "https://images.stovekin.app"
# The origin lock (ADR-0024 rule 2a): only the Cloudflare Worker holds a key.
ENVIRONMENT_VARIABLE = "RECIPE_APP_ENVIRONMENT"
PRODUCTION = "production"
ORIGIN_KEYS_VARIABLE = "ORIGIN_AUTH_KEYS"
MIN_ORIGIN_KEY_LENGTH = 32
MAX_ORIGIN_KEYS = 2
_ORIGIN_KEY = re.compile(r"[A-Za-z0-9_-]+")


def parse_origin_keys(raw: str, variable: str) -> tuple[bytes, ...]:
    """One or two comma-separated origin keys (two only while one is rotated
    out), each at least 32 URL-safe characters, all different. Errors name
    the variable, never a key."""
    keys = [part.strip() for part in raw.split(",")]
    if len(keys) > MAX_ORIGIN_KEYS:
        raise ValueError(f"{variable}: at most {MAX_ORIGIN_KEYS} keys")
    for key in keys:
        if len(key) < MIN_ORIGIN_KEY_LENGTH or not _ORIGIN_KEY.fullmatch(key):
            raise ValueError(
                f"{variable}: each key must be at least "
                f"{MIN_ORIGIN_KEY_LENGTH} characters of A-Z, a-z, 0-9, _ or -"
            )
    if len(set(keys)) != len(keys):
        raise ValueError(f"{variable}: keys must differ")
    return tuple(key.encode() for key in keys)


# The one sampler the app builds (ADR-0014 rule 8); any other is refused,
# not silently ignored.
SAMPLER = "parentbased_traceidratio"


class ConfigError(ValueError):
    """The app must not start: a required setting is missing or invalid."""


class _Settings(BaseSettings):
    # Aliases are literal strings: the pydantic mypy plugin checks them. Exact
    # variable names only, no .env file (scripts/dev.sh sources it), and
    # never the rejected value in an error, should one reach a log.
    model_config = SettingsConfigDict(
        case_sensitive=True,
        extra="ignore",
        frozen=True,
        hide_input_in_errors=True,
    )

    @classmethod
    def from_env(cls) -> Self:
        """Read os.environ; any problem is one ConfigError naming every variable."""
        try:
            return cls()
        except ValidationError as error:
            raise ConfigError(
                "; ".join(_describe(e) for e in error.errors(include_input=False))
            ) from None


class DatabaseSettings(_Settings):
    """What every command needs: where the database is."""

    database_url: SecretStr = Field(validation_alias="DATABASE_URL")

    @field_validator("database_url", mode="before")
    @classmethod
    def _check_url(cls, value: Any) -> Any:
        # The message never echoes the URL: it usually holds a password.
        if not isinstance(value, str) or not value:
            raise ValueError(f"{DATABASE_URL_VARIABLE} must be set")
        if not value.startswith(f"{DATABASE_SCHEME}://"):
            raise ValueError(
                f"{DATABASE_URL_VARIABLE} must start with {DATABASE_SCHEME}://"
            )
        return value

    @property
    def url(self) -> str:
        return self.database_url.get_secret_value()

    def summary(self) -> dict[str, str]:
        """The settings as a startup log line shows them, secrets hidden."""
        return {DATABASE_URL_VARIABLE: _redacted(self.url)}


class ApiSettings(DatabaseSettings):
    """What the API server reads."""

    cursor_signing_keys: SecretStr = Field(validation_alias="CURSOR_SIGNING_KEYS")
    cursor_active_kid: str = Field(validation_alias="CURSOR_ACTIVE_KID", min_length=1)
    api_docs: bool = Field(False, validation_alias="API_DOCS")
    connect_timeout: float = Field(
        3, gt=0, le=60, validation_alias="DATABASE_CONNECT_TIMEOUT_SECONDS"
    )
    pool_timeout: float = Field(
        2, gt=0, le=60, validation_alias="DATABASE_POOL_TIMEOUT_SECONDS"
    )
    statement_timeout: float = Field(
        3, gt=0, le=60, validation_alias="DATABASE_STATEMENT_TIMEOUT_SECONDS"
    )
    pool_size: int = Field(5, ge=1, le=100, validation_alias="DATABASE_POOL_SIZE")
    pool_max_overflow: int = Field(
        5, ge=0, le=100, validation_alias="DATABASE_POOL_MAX_OVERFLOW"
    )
    retry_after_seconds: int = Field(
        2, ge=1, le=3600, validation_alias="RETRY_AFTER_SECONDS"
    )
    request_timeout: float = Field(
        8, gt=0, le=300, validation_alias="REQUEST_TIMEOUT_SECONDS"
    )
    max_in_flight: int = Field(
        64, ge=1, le=10_000, validation_alias="MAX_IN_FLIGHT_REQUESTS"
    )
    # Whole seconds: uvicorn takes ints, and rounding a float could turn
    # 0.4 into 0, which means no drain at all.
    shutdown_grace: int = Field(
        20, ge=1, le=300, validation_alias="SHUTDOWN_GRACE_SECONDS"
    )
    keep_alive: int = Field(
        75, ge=1, le=3600, validation_alias="KEEP_ALIVE_TIMEOUT_SECONDS"
    )
    # How long /readyz answers 503 after SIGTERM before the drain starts, so
    # the load balancer stops sending new requests first (ADR-0014 rule 2).
    # 0 skips it. Whole seconds, like the drain it comes before.
    readiness_drain: int = Field(
        5, ge=0, le=60, validation_alias="READINESS_DRAIN_SECONDS"
    )
    host: str = Field("127.0.0.1", min_length=1, validation_alias="API_HOST")
    port: int = Field(8000, ge=1, le=65535, validation_alias="API_PORT")
    # /metrics listens here, never on API_PORT, so the public ingress can't
    # route to it (ADR-0014 rule 3). 0 picks a free port, which only tests
    # want: Prometheus must know the port, and the startup line names it.
    metrics_port: int = Field(9000, ge=0, le=65535, validation_alias="METRICS_PORT")
    log_level: LogLevel = Field("INFO", validation_alias="LOG_LEVEL")
    log_format: LogFormat = Field("json", validation_alias="LOG_FORMAT")
    # Tracing (ADR-0014 rule 8): the standard OTEL_* names, read and checked
    # here like every other setting, so a typo stops the start.
    otlp_endpoint: str | None = Field(
        None, validation_alias="OTEL_EXPORTER_OTLP_ENDPOINT"
    )
    service_name: str = Field(
        "recipe-app-api", min_length=1, validation_alias="OTEL_SERVICE_NAME"
    )
    sample_ratio: float = Field(
        1.0, ge=0, le=1, validation_alias="OTEL_TRACES_SAMPLER_ARG"
    )
    sampler: str | None = Field(None, validation_alias="OTEL_TRACES_SAMPLER")
    trust_incoming: bool = Field(False, validation_alias="TRACE_TRUST_INCOMING")
    # Where the photos are served (ADR-0021 rule 5): the photo host unless
    # set, such as to a local stand-in in tests.
    media_url: str = Field(MEDIA_URL, validation_alias="RECIPE_APP_MEDIA_URL")
    # ADR-0024 rule 2a. Only unset or exactly "production": a typo such as
    # "prod" must not quietly turn the origin lock off.
    environment: str | None = Field(None, validation_alias="RECIPE_APP_ENVIRONMENT")
    origin_auth_keys: SecretStr | None = Field(
        None, validation_alias="ORIGIN_AUTH_KEYS"
    )
    _keys: SigningKeys = PrivateAttr()
    _origin_keys: tuple[bytes, ...] = PrivateAttr(default=())

    @field_validator("api_docs", "trust_incoming", mode="before")
    @classmethod
    def _check_switch(cls, value: Any, info: ValidationInfo) -> bool:
        """Off unless set to true: API_DOCS maps every route and error, and
        TRACE_TRUST_INCOMING lets clients pick trace IDs (ADR-0014 rule 6).

        Anything but true or false is a typo, and the app refuses to start
        rather than guess, so pydantic's yes/on/1 are refused too.
        """
        raw = (value if isinstance(value, str) else str(value)).strip().lower()
        if raw not in ("", "true", "false"):
            if info.field_name == "api_docs":
                raise ValueError(f"{DOCS_VARIABLE} must be true or false")
            raise ValueError("must be true or false")
        return raw == "true"

    @field_validator("otlp_endpoint", mode="before")
    @classmethod
    def _check_endpoint(cls, value: Any) -> str | None:
        """Unset or empty is off; otherwise an http(s) URL with a host."""
        if value is None or not str(value).strip():
            return None
        text = str(value).strip()
        parts = urlsplit(text)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("must be an http or https URL")
        return text

    @field_validator("environment", mode="before")
    @classmethod
    def _check_environment(cls, value: Any) -> str | None:
        """Unset or empty is local development; the only other value is
        `production`, exactly. Anything else refuses to start."""
        if value is None or value == "":
            return None
        if value != PRODUCTION:
            raise ValueError(f"must be unset or exactly {PRODUCTION}")
        return PRODUCTION

    @field_validator("media_url", mode="before")
    @classmethod
    def _check_media_url(cls, value: Any) -> str:
        """Unset or empty is the photo host; otherwise an https origin, such
        as https://images.stovekin.app. http only for a local stand-in."""
        if value is None or not str(value).strip():
            return MEDIA_URL
        text = str(value).strip()
        parts = urlsplit(text)
        local = parts.hostname in ("localhost", "127.0.0.1")
        if (
            not parts.hostname
            or parts.scheme not in (("http", "https") if local else ("https",))
            or parts.path
            or parts.query
            or parts.fragment
            or parts.username
            or parts.password
        ):
            raise ValueError(
                "must be an https origin with no path or trailing slash, such as"
                " https://images.stovekin.app"
            )
        return text

    @field_validator("sampler", mode="before")
    @classmethod
    def _check_sampler(cls, value: Any) -> str | None:
        if value is None or not str(value).strip():
            return None
        if str(value).strip() != SAMPLER:
            raise ValueError(
                f"only {SAMPLER} is supported; set the share with "
                "OTEL_TRACES_SAMPLER_ARG"
            )
        return SAMPLER

    @field_validator("log_level", "log_format", mode="before")
    @classmethod
    def _normalise_choice(cls, value: Any, info: ValidationInfo) -> Any:
        """Unset or empty is the default; case and spaces don't matter."""
        if not isinstance(value, str):
            return value
        text = value.strip()
        if not text:
            return "INFO" if info.field_name == "log_level" else "json"
        return text.upper() if info.field_name == "log_level" else text.lower()

    @model_check(mode="after")
    def _parse_keys(self) -> Self:
        self._keys = _signing_keys(
            self.cursor_signing_keys.get_secret_value(), self.cursor_active_kid
        )
        return self

    @model_check(mode="after")
    def _parse_origin_keys(self) -> Self:
        """ORIGIN_AUTH_KEYS: one or two comma-separated keys (two only while
        one is rotated out), each at least 32 URL-safe characters. Required
        in production: the lock fails closed (ADR-0024 rule 2a)."""
        raw = (
            ""
            if self.origin_auth_keys is None
            else self.origin_auth_keys.get_secret_value().strip()
        )
        if not raw:
            if self.environment == PRODUCTION:
                raise ValueError(
                    f"{ORIGIN_KEYS_VARIABLE}: must be set when "
                    f"{ENVIRONMENT_VARIABLE} is {PRODUCTION}"
                )
            return self
        self._origin_keys = parse_origin_keys(raw, ORIGIN_KEYS_VARIABLE)
        return self

    @model_check(mode="after")
    def _separate_metrics_port(self) -> Self:
        if self.metrics_port == self.port:
            raise ValueError("METRICS_PORT: must differ from API_PORT")
        return self

    @property
    def tracing(self) -> TracingSettings:
        return TracingSettings(
            endpoint=self.otlp_endpoint,
            service_name=self.service_name,
            sample_ratio=self.sample_ratio,
            trust_incoming=self.trust_incoming,
        )

    @property
    def engine_limits(self) -> EngineLimits:
        return EngineLimits(
            connect_timeout=self.connect_timeout,
            pool_timeout=self.pool_timeout,
            statement_timeout=self.statement_timeout,
            pool_size=self.pool_size,
            max_overflow=self.pool_max_overflow,
        )

    @property
    def signing_keys(self) -> SigningKeys:
        return self._keys

    @property
    def origin_keys(self) -> tuple[bytes, ...]:
        """The keys the origin lock accepts; empty means the lock is off."""
        return self._origin_keys

    def summary(self) -> dict[str, str]:
        kids = ", ".join(sorted(self._keys.keys))
        return {
            **super().summary(),
            ACTIVE_KID_VARIABLE: self.cursor_active_kid,
            KEYS_VARIABLE: f"{_count(len(self._keys.keys), 'key')} ({kids})",
            DOCS_VARIABLE: str(self.api_docs).lower(),
            "DATABASE_CONNECT_TIMEOUT_SECONDS": f"{self.connect_timeout:g}",
            "DATABASE_POOL_TIMEOUT_SECONDS": f"{self.pool_timeout:g}",
            "DATABASE_STATEMENT_TIMEOUT_SECONDS": f"{self.statement_timeout:g}",
            "DATABASE_POOL_SIZE": str(self.pool_size),
            "DATABASE_POOL_MAX_OVERFLOW": str(self.pool_max_overflow),
            "RETRY_AFTER_SECONDS": str(self.retry_after_seconds),
            "REQUEST_TIMEOUT_SECONDS": f"{self.request_timeout:g}",
            "MAX_IN_FLIGHT_REQUESTS": str(self.max_in_flight),
            "SHUTDOWN_GRACE_SECONDS": str(self.shutdown_grace),
            "KEEP_ALIVE_TIMEOUT_SECONDS": str(self.keep_alive),
            "READINESS_DRAIN_SECONDS": str(self.readiness_drain),
            "API_HOST": self.host,
            "API_PORT": str(self.port),
            "METRICS_PORT": str(self.metrics_port),
            "LOG_LEVEL": self.log_level,
            "LOG_FORMAT": self.log_format,
            "OTEL_EXPORTER_OTLP_ENDPOINT": (
                redacted_endpoint(self.otlp_endpoint)
                if self.otlp_endpoint
                else "(tracing off)"
            ),
            "OTEL_SERVICE_NAME": self.service_name,
            "OTEL_TRACES_SAMPLER_ARG": f"{self.sample_ratio:g}",
            "TRACE_TRUST_INCOMING": str(self.trust_incoming).lower(),
            MEDIA_URL_VARIABLE: self.media_url,
            ENVIRONMENT_VARIABLE: self.environment or "(development)",
            ORIGIN_KEYS_VARIABLE: (
                _count(len(self._origin_keys), "key")
                if self._origin_keys
                else "(origin lock off)"
            ),
        }


class SyncSettings(DatabaseSettings):
    """What `recipe-app db sync` reads."""

    data_dir: Path = Field(DEFAULT_DATA_DIR, validation_alias="RECIPE_APP_DATA_DIR")

    @field_validator("data_dir", mode="before")
    @classmethod
    def _default_when_empty(cls, value: Any) -> Any:
        return value or DEFAULT_DATA_DIR

    @field_validator("data_dir", mode="after")
    @classmethod
    def _check_dir(cls, value: Path) -> Path:
        if not value.is_dir():
            raise ValueError(
                f"data directory {str(value)!r} not found; set {DATA_DIR_VARIABLE}"
            )
        return value


def _signing_keys(raw: str, active: str) -> SigningKeys:
    """A JSON object of kid -> base64url key. Errors name kids, never keys."""
    try:
        encoded = json.loads(raw)
    except ValueError:
        raise ValueError(f"{KEYS_VARIABLE} is not a JSON object") from None
    if not isinstance(encoded, dict) or not all(
        isinstance(kid, str) and kid and isinstance(key, str)
        for kid, key in encoded.items()
    ):
        raise ValueError(f"{KEYS_VARIABLE} must map key ids to base64url strings")

    keys: dict[str, bytes] = {}
    for kid, key in encoded.items():
        try:
            keys[kid] = base64.b64decode(
                key + "=" * (-len(key) % 4), altchars=b"-_", validate=True
            )
        except (binascii.Error, ValueError):
            raise ValueError(f"{KEYS_VARIABLE}: key {kid!r} is not base64url") from None
    try:
        return SigningKeys(active_kid=active, keys=keys)
    except ValueError as error:
        # The domain names kids, never key material; say which variable to fix.
        variable = ACTIVE_KID_VARIABLE if active not in keys else KEYS_VARIABLE
        raise ValueError(f"{variable}: {error}") from None


def _describe(error: ErrorDetails) -> str:
    """One readable sentence per error, from the variable name and our message.

    Pydantic's own messages never quote the input here (include_input=False,
    hide_input_in_errors), and ours never hold a value either.
    """
    variable = str(error["loc"][0]) if error["loc"] else ""
    if error["type"] == "missing":
        return f"{variable} must be set"
    message = error["msg"].removeprefix("Value error, ")
    if not variable or message.startswith(variable):
        return message
    return f"{variable}: {message}"


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def _redacted(url: str) -> str:
    """Scheme, user, host, port and database only.

    The query is dropped whole, not filtered: libpq-style options such as
    `?password=...` or `?sslpassword=...` carry secrets, and a list of names
    to hide would miss the next one.
    """
    try:
        parsed = make_url(url)
    except ArgumentError:
        return "(unparseable)"
    shown = parsed.set(query={}).render_as_string(hide_password=True)
    return f"{shown}?***" if parsed.query else shown
