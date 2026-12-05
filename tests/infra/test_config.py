"""Settings from the environment (ADR-0013 rule 8, ADR-0005 rule 7)."""

import base64
import json
from pathlib import Path

import pytest

from recipe_app.infra.config import (
    ApiSettings,
    ConfigError,
    DatabaseSettings,
    SyncSettings,
)
from recipe_app.infra.tracing import TracingSettings

KEY = base64.urlsafe_b64encode(b"k" * 32).decode().rstrip("=")
PASSWORD = "p%40ssw0rd-hunter2"  # noqa: S105 (a test value, never a real one)
URL = f"postgresql+asyncpg://recipe_app:{PASSWORD}@localhost:5432/recipe_app"
VARIABLES = (
    "DATABASE_URL",
    "CURSOR_SIGNING_KEYS",
    "CURSOR_ACTIVE_KID",
    "API_DOCS",
    "RECIPE_APP_DATA_DIR",
    "LOG_LEVEL",
    "LOG_FORMAT",
    "REQUEST_TIMEOUT_SECONDS",
    "MAX_IN_FLIGHT_REQUESTS",
    "SHUTDOWN_GRACE_SECONDS",
    "KEEP_ALIVE_TIMEOUT_SECONDS",
    "READINESS_DRAIN_SECONDS",
    "API_HOST",
    "API_PORT",
    "METRICS_PORT",
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "OTEL_SERVICE_NAME",
    "OTEL_TRACES_SAMPLER_ARG",
    "OTEL_TRACES_SAMPLER",
    "TRACE_TRUST_INCOMING",
    "RECIPE_APP_MEDIA_URL",
    "RECIPE_APP_ENVIRONMENT",
    "ORIGIN_AUTH_KEYS",
)


@pytest.fixture
def environ(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """A clean slate for every variable the settings read."""
    for name in VARIABLES:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def set_api(
    environ: pytest.MonkeyPatch, keys: object = None, active: str = "a"
) -> None:
    environ.setenv("DATABASE_URL", URL)
    raw = keys if isinstance(keys, str) else json.dumps(keys or {"a": KEY})
    environ.setenv("CURSOR_SIGNING_KEYS", raw)
    environ.setenv("CURSOR_ACTIVE_KID", active)


# DATABASE_URL


def test_database_url_loads(environ: pytest.MonkeyPatch) -> None:
    environ.setenv("DATABASE_URL", URL)

    assert DatabaseSettings.from_env().url == URL


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param(None, "DATABASE_URL must be set", id="unset"),
        pytest.param("", "DATABASE_URL must be set", id="empty"),
        pytest.param(
            "postgresql://u:hunter2@localhost/db",
            r"DATABASE_URL must start with postgresql\+asyncpg://",
            id="sync-driver",
        ),
    ],
)
def test_bad_database_url_refuses_to_start(
    environ: pytest.MonkeyPatch, value: str | None, expected: str
) -> None:
    if value is not None:
        environ.setenv("DATABASE_URL", value)

    with pytest.raises(ConfigError, match=expected) as caught:
        DatabaseSettings.from_env()

    assert "hunter2" not in str(caught.value)


def test_the_url_is_secret_when_printed(environ: pytest.MonkeyPatch) -> None:
    environ.setenv("DATABASE_URL", URL)

    settings = DatabaseSettings.from_env()

    assert PASSWORD not in repr(settings)
    assert PASSWORD not in str(settings)


def test_the_summary_hides_the_password(environ: pytest.MonkeyPatch) -> None:
    environ.setenv("DATABASE_URL", URL)

    summary = DatabaseSettings.from_env().summary()

    assert summary == {
        "DATABASE_URL": "postgresql+asyncpg://recipe_app:***@localhost:5432/recipe_app"
    }


@pytest.mark.parametrize(
    "query",
    ["?password=s3cret", "?sslpassword=s3cret&ssl=require", "?options=-c%20x%3Ds3cret"],
)
def test_the_summary_drops_the_query(environ: pytest.MonkeyPatch, query: str) -> None:
    """A password can sit in the query, not only before the @ (review of #127)."""
    environ.setenv("DATABASE_URL", f"postgresql+asyncpg://u@db:5432/app{query}")

    summary = DatabaseSettings.from_env().summary()

    assert summary == {"DATABASE_URL": "postgresql+asyncpg://u@db:5432/app?***"}
    assert "s3cret" not in str(summary)


def test_names_are_exact(environ: pytest.MonkeyPatch) -> None:
    """Only DATABASE_URL counts; a lower-case look-alike is not read."""
    environ.setenv("database_url", URL)

    with pytest.raises(ConfigError, match="DATABASE_URL must be set"):
        DatabaseSettings.from_env()


# The cursor keys and API_DOCS


def test_keys_load(environ: pytest.MonkeyPatch) -> None:
    set_api(environ, {"a": KEY, "b": KEY}, active="b")

    keys = ApiSettings.from_env().signing_keys

    assert keys.active_kid == "b"
    assert keys.keys == {"a": b"k" * 32, "b": b"k" * 32}


@pytest.mark.parametrize(
    ("keys", "active", "expected"),
    [
        pytest.param("{nope", "a", "not a JSON object", id="not-json"),
        pytest.param(["a"], "a", "must map key ids", id="not-object"),
        pytest.param({"a": 1}, "a", "must map key ids", id="not-string"),
        pytest.param(
            {"a": "!!!"},
            "a",
            "^CURSOR_SIGNING_KEYS: key 'a' is not base64url$",
            id="not-base64",
        ),
        pytest.param(
            {"a": KEY}, "b", "^CURSOR_ACTIVE_KID: .*not in keys", id="active-missing"
        ),
        pytest.param(
            {"a": "c2hvcnQ"}, "a", "^CURSOR_SIGNING_KEYS: .*shorter than 32", id="short"
        ),
    ],
)
def test_bad_keys_refuse_to_start(
    environ: pytest.MonkeyPatch, keys: object, active: str, expected: str
) -> None:
    set_api(environ, keys, active)

    with pytest.raises(ConfigError, match=expected) as caught:
        ApiSettings.from_env()

    assert KEY not in str(caught.value)


def test_unset_keys_name_both_variables(environ: pytest.MonkeyPatch) -> None:
    environ.setenv("DATABASE_URL", URL)

    with pytest.raises(ConfigError) as caught:
        ApiSettings.from_env()

    assert str(caught.value) == (
        "CURSOR_SIGNING_KEYS must be set; CURSOR_ACTIVE_KID must be set"
    )


def test_every_problem_is_reported_at_once(environ: pytest.MonkeyPatch) -> None:
    """One restart shows every mistake, not one per restart."""
    environ.setenv("API_DOCS", "yes")

    with pytest.raises(ConfigError) as caught:
        ApiSettings.from_env()

    message = str(caught.value)
    for part in ("DATABASE_URL", "CURSOR_SIGNING_KEYS", "API_DOCS"):
        assert part in message


def test_the_keys_are_secret_when_printed(environ: pytest.MonkeyPatch) -> None:
    set_api(environ)

    settings = ApiSettings.from_env()

    assert KEY not in repr(settings)
    assert KEY not in str(settings.summary())


def test_the_api_summary_names_kids_not_keys(environ: pytest.MonkeyPatch) -> None:
    set_api(environ, {"b": KEY, "a": KEY}, active="b")

    summary = ApiSettings.from_env().summary()

    assert summary["CURSOR_SIGNING_KEYS"] == "2 keys (a, b)"
    assert summary["CURSOR_ACTIVE_KID"] == "b"
    assert summary["API_DOCS"] == "false"
    assert summary["LOG_LEVEL"] == "INFO"
    assert summary["LOG_FORMAT"] == "json"


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, False), ("", False), ("false", False), ("true", True), (" TRUE ", True)],
)
def test_docs_flag(
    environ: pytest.MonkeyPatch, value: str | None, expected: bool
) -> None:
    set_api(environ)
    if value is not None:
        environ.setenv("API_DOCS", value)

    assert ApiSettings.from_env().api_docs is expected


@pytest.mark.parametrize("value", ["1", "yes", "on", "ture"])
def test_bad_docs_flag_refuses_to_start(
    environ: pytest.MonkeyPatch, value: str
) -> None:
    set_api(environ)
    environ.setenv("API_DOCS", value)

    with pytest.raises(ConfigError, match=r"^API_DOCS must be true or false$"):
        ApiSettings.from_env()


# RECIPE_APP_DATA_DIR


def test_sync_needs_no_cursor_keys(environ: pytest.MonkeyPatch) -> None:
    environ.setenv("DATABASE_URL", URL)

    assert SyncSettings.from_env().data_dir == Path("data")


def test_data_dir_from_env(environ: pytest.MonkeyPatch, tmp_path: Path) -> None:
    environ.setenv("DATABASE_URL", URL)
    environ.setenv("RECIPE_APP_DATA_DIR", str(tmp_path))

    assert SyncSettings.from_env().data_dir == tmp_path


def test_empty_data_dir_is_the_default(environ: pytest.MonkeyPatch) -> None:
    environ.setenv("DATABASE_URL", URL)
    environ.setenv("RECIPE_APP_DATA_DIR", "")

    assert SyncSettings.from_env().data_dir == Path("data")


def test_missing_data_dir_refuses_to_start(
    environ: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    environ.setenv("DATABASE_URL", URL)
    environ.setenv("RECIPE_APP_DATA_DIR", str(tmp_path / "nope"))

    with pytest.raises(ConfigError, match="RECIPE_APP_DATA_DIR"):
        SyncSettings.from_env()


# LOG_LEVEL and LOG_FORMAT


def test_log_defaults_are_info_and_json(environ: pytest.MonkeyPatch) -> None:
    set_api(environ)

    settings = ApiSettings.from_env()

    assert (settings.log_level, settings.log_format) == ("INFO", "json")


@pytest.mark.parametrize(
    ("level", "fmt", "expected"),
    [
        ("debug", " TEXT ", ("DEBUG", "text")),
        ("", "", ("INFO", "json")),
        ("Warning", "json", ("WARNING", "json")),
    ],
)
def test_log_settings_ignore_case_and_spaces(
    environ: pytest.MonkeyPatch, level: str, fmt: str, expected: tuple[str, str]
) -> None:
    set_api(environ)
    environ.setenv("LOG_LEVEL", level)
    environ.setenv("LOG_FORMAT", fmt)

    settings = ApiSettings.from_env()

    assert (settings.log_level, settings.log_format) == expected


@pytest.mark.parametrize(
    ("name", "value"), [("LOG_LEVEL", "verbose"), ("LOG_FORMAT", "xml")]
)
def test_bad_log_settings_refuse_to_start(
    environ: pytest.MonkeyPatch, name: str, value: str
) -> None:
    set_api(environ)
    environ.setenv(name, value)

    with pytest.raises(ConfigError, match=f"^{name}: ") as caught:
        ApiSettings.from_env()

    assert value not in str(caught.value)


# The server's limits (ADR-0013 rule 7)


def test_server_defaults(environ: pytest.MonkeyPatch) -> None:
    set_api(environ)

    settings = ApiSettings.from_env()

    assert settings.request_timeout == 8
    assert settings.max_in_flight == 64
    assert settings.shutdown_grace == 20
    # Above a load balancer's 60 s idle timeout, so the balancer closes first.
    assert settings.keep_alive == 75
    assert settings.readiness_drain == 5
    # Loopback unless told otherwise; the image sets API_HOST=0.0.0.0.
    assert (settings.host, settings.port) == ("127.0.0.1", 8000)
    # Its own port, never the API's (ADR-0014 rule 3).
    assert settings.metrics_port == 9000


def test_server_settings_load(environ: pytest.MonkeyPatch) -> None:
    set_api(environ)
    environ.setenv("REQUEST_TIMEOUT_SECONDS", "2.5")
    environ.setenv("MAX_IN_FLIGHT_REQUESTS", "10")
    environ.setenv("SHUTDOWN_GRACE_SECONDS", "5")
    environ.setenv("KEEP_ALIVE_TIMEOUT_SECONDS", "90")
    environ.setenv("READINESS_DRAIN_SECONDS", "0")
    environ.setenv("API_HOST", "0.0.0.0")  # noqa: S104 (a test value)
    environ.setenv("API_PORT", "9000")
    environ.setenv("METRICS_PORT", "9100")

    settings = ApiSettings.from_env()

    assert settings.request_timeout == 2.5
    assert settings.max_in_flight == 10
    assert settings.shutdown_grace == 5
    assert settings.keep_alive == 90
    assert settings.readiness_drain == 0
    assert (settings.host, settings.port) == ("0.0.0.0", 9000)  # noqa: S104
    assert settings.metrics_port == 9100


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("REQUEST_TIMEOUT_SECONDS", "0"),
        ("REQUEST_TIMEOUT_SECONDS", "soon"),
        ("MAX_IN_FLIGHT_REQUESTS", "0"),
        ("MAX_IN_FLIGHT_REQUESTS", "1.5"),
        ("SHUTDOWN_GRACE_SECONDS", "-1"),
        # Whole seconds: 0.4 would round to 0, no drain at all.
        ("SHUTDOWN_GRACE_SECONDS", "0.4"),
        ("SHUTDOWN_GRACE_SECONDS", "0"),
        ("KEEP_ALIVE_TIMEOUT_SECONDS", "0"),
        ("KEEP_ALIVE_TIMEOUT_SECONDS", "1.5"),
        ("READINESS_DRAIN_SECONDS", "-1"),
        ("READINESS_DRAIN_SECONDS", "2.5"),
        ("READINESS_DRAIN_SECONDS", "61"),
        ("API_PORT", "70000"),
        ("METRICS_PORT", "70000"),
        ("OTEL_EXPORTER_OTLP_ENDPOINT", "collector:4318"),
        ("OTEL_EXPORTER_OTLP_ENDPOINT", "grpc://collector:4317"),
        ("OTEL_SERVICE_NAME", ""),
        ("OTEL_TRACES_SAMPLER_ARG", "1.5"),
        ("OTEL_TRACES_SAMPLER_ARG", "-0.1"),
        ("OTEL_TRACES_SAMPLER_ARG", "half"),
        ("OTEL_TRACES_SAMPLER", "always_on"),
        ("TRACE_TRUST_INCOMING", "yes"),
        ("METRICS_PORT", "8000"),
        ("RECIPE_APP_MEDIA_URL", "images.stovekin.app"),
        ("RECIPE_APP_MEDIA_URL", "http://images.stovekin.app"),
        ("RECIPE_APP_MEDIA_URL", "https://images.stovekin.app/"),
        ("RECIPE_APP_MEDIA_URL", "https://images.stovekin.app/dishes"),
        ("RECIPE_APP_MEDIA_URL", "https://images.stovekin.app?v=1"),
        ("RECIPE_APP_MEDIA_URL", "https://user:pw@images.stovekin.app"),
        ("RECIPE_APP_MEDIA_URL", "ftp://images.stovekin.app"),
    ],
)
def test_bad_server_settings_refuse_to_start(
    environ: pytest.MonkeyPatch, name: str, value: str
) -> None:
    set_api(environ)
    environ.setenv(name, value)

    with pytest.raises(ConfigError, match=f"^{name}: "):
        ApiSettings.from_env()


def test_tracing_is_off_by_default(environ: pytest.MonkeyPatch) -> None:
    set_api(environ)

    tracing = ApiSettings.from_env().tracing

    assert tracing == TracingSettings()
    assert tracing.endpoint is None


def test_tracing_settings_load(environ: pytest.MonkeyPatch) -> None:
    """ADR-0014 rule 8: the standard OTEL_* names, checked like any setting."""
    set_api(environ)
    environ.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://otel:secret@jaeger:4318")
    environ.setenv("OTEL_SERVICE_NAME", "recipe-api-eu")
    environ.setenv("OTEL_TRACES_SAMPLER_ARG", "0.25")
    environ.setenv("OTEL_TRACES_SAMPLER", "parentbased_traceidratio")
    environ.setenv("TRACE_TRUST_INCOMING", "true")

    settings = ApiSettings.from_env()

    assert settings.tracing == TracingSettings(
        endpoint="http://otel:secret@jaeger:4318",
        service_name="recipe-api-eu",
        sample_ratio=0.25,
        trust_incoming=True,
    )
    summary = settings.summary()
    assert summary["OTEL_EXPORTER_OTLP_ENDPOINT"] == "http://jaeger:4318"
    assert "secret" not in str(summary)
    assert summary["TRACE_TRUST_INCOMING"] == "true"


def test_an_empty_endpoint_is_off(environ: pytest.MonkeyPatch) -> None:
    set_api(environ)
    environ.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", " ")

    assert ApiSettings.from_env().tracing.endpoint is None


# RECIPE_APP_MEDIA_URL (ADR-0021 rule 5)


def test_photos_are_on_the_photo_host_by_default(
    environ: pytest.MonkeyPatch,
) -> None:
    set_api(environ)

    settings = ApiSettings.from_env()

    assert settings.media_url == "https://images.stovekin.app"
    assert settings.summary()["RECIPE_APP_MEDIA_URL"] == "https://images.stovekin.app"


@pytest.mark.parametrize(
    "value",
    [
        "https://images.stovekin.app",
        " https://images.stovekin.app ",
        "http://localhost:9000",
    ],
)
def test_media_url_loads(environ: pytest.MonkeyPatch, value: str) -> None:
    set_api(environ)
    environ.setenv("RECIPE_APP_MEDIA_URL", value)

    settings = ApiSettings.from_env()

    assert settings.media_url == value.strip()
    assert settings.summary()["RECIPE_APP_MEDIA_URL"] == value.strip()


def test_an_empty_media_url_is_the_photo_host(environ: pytest.MonkeyPatch) -> None:
    set_api(environ)
    environ.setenv("RECIPE_APP_MEDIA_URL", " ")

    assert ApiSettings.from_env().media_url == "https://images.stovekin.app"


# RECIPE_APP_ENVIRONMENT and ORIGIN_AUTH_KEYS (ADR-0024 rule 2a)

ORIGIN_KEY = "Ab3_-" * 8
OTHER_ORIGIN_KEY = "Zy9-_" * 8


def test_the_origin_lock_is_off_by_default(environ: pytest.MonkeyPatch) -> None:
    set_api(environ)

    settings = ApiSettings.from_env()

    assert settings.environment is None
    assert settings.origin_keys == ()
    assert settings.summary()["ORIGIN_AUTH_KEYS"] == "(origin lock off)"
    assert settings.summary()["RECIPE_APP_ENVIRONMENT"] == "(development)"


def test_production_needs_an_origin_key(environ: pytest.MonkeyPatch) -> None:
    """The lock fails closed: no deploy route can ship without it."""
    set_api(environ)
    environ.setenv("RECIPE_APP_ENVIRONMENT", "production")

    with pytest.raises(
        ConfigError,
        match=(
            r"^ORIGIN_AUTH_KEYS: must be set when "
            r"RECIPE_APP_ENVIRONMENT is production$"
        ),
    ):
        ApiSettings.from_env()


@pytest.mark.parametrize("value", ["prod", "Production", "production ", "staging"])
def test_an_unknown_environment_refuses_to_start(
    environ: pytest.MonkeyPatch, value: str
) -> None:
    """A typo must not quietly turn the lock off."""
    set_api(environ)
    environ.setenv("ORIGIN_AUTH_KEYS", ORIGIN_KEY)
    environ.setenv("RECIPE_APP_ENVIRONMENT", value)

    with pytest.raises(
        ConfigError,
        match=r"^RECIPE_APP_ENVIRONMENT: must be unset or exactly production$",
    ):
        ApiSettings.from_env()


def test_production_with_keys_loads(environ: pytest.MonkeyPatch) -> None:
    set_api(environ)
    environ.setenv("RECIPE_APP_ENVIRONMENT", "production")
    environ.setenv("ORIGIN_AUTH_KEYS", f"{ORIGIN_KEY}, {OTHER_ORIGIN_KEY}")

    settings = ApiSettings.from_env()

    assert settings.environment == "production"
    assert settings.origin_keys == (ORIGIN_KEY.encode(), OTHER_ORIGIN_KEY.encode())
    summary = settings.summary()
    assert summary["ORIGIN_AUTH_KEYS"] == "2 keys"
    assert ORIGIN_KEY not in str(summary)
    assert ORIGIN_KEY not in repr(settings)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("short", "each key must be at least 32", id="short"),
        pytest.param("a" * 31 + " " + "b", "each key must be at least 32", id="space"),
        pytest.param("é" * 40, "each key must be at least 32", id="not-url-safe"),
        pytest.param(f"{ORIGIN_KEY},", "each key must be at least 32", id="empty-part"),
        pytest.param(
            ",".join([ORIGIN_KEY, OTHER_ORIGIN_KEY, "c" * 40]), "at most 2", id="three"
        ),
        pytest.param(f"{ORIGIN_KEY},{ORIGIN_KEY}", "keys must differ", id="twice"),
    ],
)
def test_bad_origin_keys_refuse_to_start(
    environ: pytest.MonkeyPatch, value: str, expected: str
) -> None:
    set_api(environ)
    environ.setenv("ORIGIN_AUTH_KEYS", value)

    with pytest.raises(ConfigError, match=f"^ORIGIN_AUTH_KEYS: {expected}") as caught:
        ApiSettings.from_env()

    assert ORIGIN_KEY not in str(caught.value)
