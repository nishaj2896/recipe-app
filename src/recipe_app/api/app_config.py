"""The mobile app's launch config (stovekin-mobile ADR-0010 rule 10).

Read once at startup from app_config.toml, next to this module, and
refused at startup if it is inconsistent, so a typo can never lock every
phone out: a minimum may not be above the newest released build.
"""

import re
import tomllib
from datetime import date
from importlib.resources import files

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

FLAG_NAME = r"^[a-z][a-z0-9_]{0,63}$"


class ReleasedBuild(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    build: int = Field(ge=1)
    date: date


class PlatformFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    min_build: int = Field(ge=0)
    recommended_build: int = Field(ge=0)
    released: tuple[ReleasedBuild, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> "PlatformFile":
        builds = [r.build for r in self.released]
        if builds != sorted(set(builds)):
            raise ValueError("released builds must be unique and listed oldest first")
        newest = builds[-1] if builds else 0
        if self.recommended_build < self.min_build:
            raise ValueError("recommended_build must be at least min_build")
        if self.recommended_build > newest:
            raise ValueError(
                f"recommended_build {self.recommended_build} is above the newest "
                f"released build {newest}: it would block or nag every phone"
            )
        return self


class AppConfigFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ios: PlatformFile
    android: PlatformFile
    flags: dict[str, StrictBool] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _flag_names(self) -> "AppConfigFile":
        for name in self.flags:
            if not re.fullmatch(FLAG_NAME, name):
                raise ValueError(f"flag name {name!r} must be lower_snake_case")
        return self


def parse_app_config(text: str) -> AppConfigFile:
    return AppConfigFile.model_validate(tomllib.loads(text))


def load_app_config() -> AppConfigFile:
    source = files("recipe_app.api").joinpath("app_config.toml").read_text("utf-8")
    return parse_app_config(source)
