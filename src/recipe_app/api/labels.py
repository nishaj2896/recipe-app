"""The words both apps show for the fixed lists (ADR-0025).

Read once at startup from labels.toml, next to this module, and refused at
startup (and in CI) if a tag the recipes use has no label, so a new cuisine
or mood can never reach the apps as a blank chip.
"""

import tomllib
from collections.abc import Sequence
from enum import StrEnum
from importlib.resources import files

from pydantic import BaseModel, ConfigDict, Field, model_validator

from recipe_app.domain.tags import Allergen, Course, Cuisine, Mood, Weather

ID = r"^[a-z0-9]+(-[a-z0-9]+)*$"
# Plain words only: no markup, no line breaks.
TEXT = r"^[^<>\n\r\t]+$"


class _Item(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=ID, max_length=40)
    label: str = Field(pattern=TEXT, max_length=40)


class Choice(_Item):
    pass


class Diet(_Item):
    short: str = Field(pattern=TEXT, max_length=20)
    hint: str = Field(pattern=TEXT, max_length=80)


class CourseLabel(_Item):
    short: str = Field(pattern=TEXT, max_length=20)


class WeatherLabel(_Item):
    pick: str = Field(pattern=TEXT, max_length=30)


class FreeFrom(_Item):
    hint: str = Field(pattern=TEXT, max_length=80)


def _ids(items: Sequence[_Item], name: str) -> list[str]:
    ids = [item.id for item in items]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{name}: an id is listed twice")
    return ids


def _matches(items: Sequence[_Item], tags: type[StrEnum], name: str) -> None:
    listed = set(_ids(items, name))
    known = {tag.value for tag in tags}
    if missing := sorted(known - listed):
        raise ValueError(f"{name}: no label for {', '.join(missing)}")
    if unknown := sorted(listed - known):
        raise ValueError(f"{name}: {', '.join(unknown)} is not a known tag")


class LabelsFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    diets: tuple[Diet, ...] = Field(min_length=1)
    times: tuple[Choice, ...] = Field(min_length=1)
    courses: tuple[CourseLabel, ...]
    moods: tuple[Choice, ...]
    weather: tuple[WeatherLabel, ...]
    cuisines: tuple[Choice, ...]
    allergens: tuple[Choice, ...]
    free_from: tuple[FreeFrom, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _complete(self) -> "LabelsFile":
        _ids(self.diets, "diets")
        _ids(self.times, "times")
        _ids(self.free_from, "free_from")
        _matches(self.courses, Course, "courses")
        _matches(self.moods, Mood, "moods")
        _matches(self.weather, Weather, "weather")
        _matches(self.cuisines, Cuisine, "cuisines")
        _matches(self.allergens, Allergen, "allergens")
        return self


def parse_labels(text: str) -> LabelsFile:
    return LabelsFile.model_validate(tomllib.loads(text))


def load_labels() -> LabelsFile:
    source = files("recipe_app.api").joinpath("labels.toml").read_text("utf-8")
    return parse_labels(source)
