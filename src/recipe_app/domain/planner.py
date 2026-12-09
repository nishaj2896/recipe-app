"""Plan my week: dinner plates for a run of days (ADR-0023).

Pure and deterministic: the same candidates, request and seed give the same
week. The repository supplies the candidates (every recipe that passes the
food rules); this module builds plates, scores them and keeps the variety
rules.
"""

import random
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from enum import StrEnum
from functools import cached_property
from uuid import UUID

from recipe_app.domain.catalog import Ingredient, IngredientClass
from recipe_app.domain.matching import (
    AllStaplesMatch,
    Pantry,
    ScoredMatch,
    match_recipe,
)
from recipe_app.domain.nutrition_facts import Badge
from recipe_app.domain.recipe import Recipe
from recipe_app.domain.tags import Course, Cuisine

MAX_DAYS = 7
PROTEIN_STEPS = (20, 25, 30, 35)
DEFAULT_DINNER_TIME = time(19, 0)
LIGHTER_PLATE_KCAL = 450
BALANCED_PLATE_CARBS_G = 30
# A wait this long starts the evening (or earlier) before (rule 11).
LONG_WAIT_MINUTES = 8 * 60
MAX_SAME_CUISINE = 3
MAX_NAAN = 2
MAX_RICE = 3
MAX_SAME_SIDE = 2
IMPROVE_ROUNDS = 3
# How many of a day's best plates a swap or an improvement round looks at.
SHORTLIST = 40
ALTERNATIVES = 3
# The courses a plate is built from: the repository only needs these.
PLAN_COURSES = frozenset(
    {Course.MAINS, Course.RICE_BREADS, Course.SIDES, Course.SALADS, Course.BREAKFAST}
)


class Goal(StrEnum):
    HIGH_PROTEIN = "high_protein"
    LIGHTER_MEALS = "lighter_meals"
    BALANCED_CARBS = "balanced_carbs"
    NONE = "none"


class PlateKind(StrEnum):
    WITH_CARB = "with_carb"
    COMPLETE = "complete"


class MainProtein(StrEnum):
    FISH = "fish"
    CHICKEN = "chicken"
    MEAT = "meat"
    EGG = "egg"
    PANEER = "paneer"
    TOFU_SOYA = "tofu_soya"
    DAL = "dal"
    OTHER = "other"


class SwapPart(StrEnum):
    PLATE = "plate"
    MAIN = "main"
    SIDE = "side"


class ReasonKind(StrEnum):
    REUSES = "reuses"
    IN_KITCHEN = "in_kitchen"
    BUY = "buy"


# Rule 3: sides only come from the main's own cuisine family.
_FAMILIES: tuple[frozenset[Cuisine], ...] = (
    frozenset(
        {
            Cuisine.NORTH_INDIAN,
            Cuisine.SOUTH_INDIAN,
            Cuisine.EAST_INDIAN,
            Cuisine.WEST_INDIAN,
            Cuisine.STREET_FOOD,
            Cuisine.SOUTH_ASIAN,
        }
    ),
    frozenset({Cuisine.CHINESE, Cuisine.INDO_CHINESE}),
    frozenset({Cuisine.JAPANESE}),
    frozenset({Cuisine.KOREAN}),
    frozenset({Cuisine.THAI, Cuisine.SOUTHEAST_ASIAN}),
    frozenset({Cuisine.MIDDLE_EASTERN, Cuisine.MEDITERRANEAN}),
    frozenset({Cuisine.ITALIAN}),
    frozenset({Cuisine.FRENCH, Cuisine.SPANISH_PORTUGUESE, Cuisine.EUROPEAN}),
    frozenset({Cuisine.AMERICAN_BRITISH}),
    frozenset({Cuisine.MEXICAN_LATIN}),
    frozenset({Cuisine.AFRICAN_CARIBBEAN}),
)
FAMILY_OF: Mapping[Cuisine, int] = {
    cuisine: index for index, family in enumerate(_FAMILIES) for cuisine in family
}

EGG_IDS = frozenset({"egg", "duck-egg", "quail-egg"})
# Rule 10: chicken ids that don't start with "chicken".
OTHER_CHICKEN_IDS = frozenset({"country-chicken"})
# Rule 3: a main with one of these is a whole dinner on its own.
COMPLETE_CATEGORIES = frozenset(
    {"rice-and-grains", "pasta-and-noodles", "bread-bakery-and-snacks"}
)
# Crumbs, crunchy toppings and biscuits are not a dinner's carb.
NOT_A_CARB = frozenset(
    {
        "amaretti",
        "boondi",
        "breadcrumbs",
        "chocolate-sandwich-cookies",
        "digestive-biscuits",
        "glucose-biscuits",
        "graham-crackers",
        "ladyfingers",
        "marie-biscuits",
        "panko",
        "papad",
        "popcorn-kernels",
        "puffed-rice",
        "rice-wafers",
        "rusk",
        "sev",
        "wafer-biscuits",
    }
)
# Rule 3: the everyday carb for an Indian main with no carb pick.
PHULKA_ID = UUID("01a188ac-05a7-7dde-b069-03b15b2dd2b3")
STEAMED_RICE_ID = UUID("01a245a1-6dd8-70cf-a294-50bb5a83afc7")
EVERYDAY_CARB: Mapping[Cuisine, UUID] = {
    Cuisine.NORTH_INDIAN: PHULKA_ID,
    Cuisine.STREET_FOOD: PHULKA_ID,
    Cuisine.SOUTH_INDIAN: STEAMED_RICE_ID,
    Cuisine.EAST_INDIAN: STEAMED_RICE_ID,
    Cuisine.WEST_INDIAN: STEAMED_RICE_ID,
    Cuisine.SOUTH_ASIAN: STEAMED_RICE_ID,
}

# Ingredients that spoil within days: sharing one across the week is reuse
# (rule 8). Staples never count; they are assumed in every kitchen.
PERISHABLE_CATEGORIES = frozenset(
    {
        "vegetables",
        "fresh-herbs",
        "fruits",
        "dairy-and-eggs",
        "meat-and-poultry",
        "fish-and-seafood",
        "tofu-and-plant-proteins",
    }
)


@dataclass(frozen=True, slots=True)
class Weights:
    """Rule 8's score, in one place so each weight has a test."""

    goal_fit: float = 3.0
    pantry: float = 2.0
    use_up: float = 1.5
    saved_main: float = 1.0
    saved_side: float = 0.3
    reuse_each: float = 1.0
    reuse_cap: int = 2
    fresh_side: float = 0.3
    # Seeds after the first add up to this much noise, so Shuffle moves.
    shuffle_jitter: float = 1.5


WEIGHTS = Weights()


@dataclass(frozen=True, eq=False)
class Plate:
    """Equal by its parts' ids: hashing whole recipes is too slow for the
    planner's lookups. The rules read the cached properties many times a
    plan, so they are worked out once a plate.
    """

    main: Recipe
    carb: Recipe | None = None
    side: Recipe | None = None

    @property
    def key(self) -> tuple[UUID, UUID | None, UUID | None]:
        return (
            self.main.id,
            None if self.carb is None else self.carb.id,
            None if self.side is None else self.side.id,
        )

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Plate) and self.key == other.key

    def __hash__(self) -> int:
        return hash(self.key)

    @cached_property
    def protein(self) -> "MainProtein":
        return main_protein(self.main)

    @cached_property
    def carb_kind(self) -> str | None:
        return carb_kind(self)

    @cached_property
    def perishables(self) -> frozenset[str]:
        return perishables(self)

    @property
    def kind(self) -> PlateKind:
        return PlateKind.COMPLETE if self.carb is None else PlateKind.WITH_CARB

    @property
    def parts(self) -> tuple[Recipe, ...]:
        return tuple(r for r in (self.main, self.carb, self.side) if r is not None)

    @property
    def sides(self) -> tuple[Recipe, ...]:
        return tuple(r for r in (self.carb, self.side) if r is not None)

    @property
    def total_minutes(self) -> int:
        """Sides cook alongside the main, so the longest part sets it (rule 4)."""
        return max(part.total_minutes for part in self.parts)

    def _sum(self, attribute: str) -> float:
        return sum(
            float(getattr(part.nutrition, attribute))
            for part in self.parts
            if part.nutrition is not None
        )

    @property
    def protein_g(self) -> float:
        return round(self._sum("protein_g"), 1)

    @property
    def fibre_g(self) -> float:
        return round(self._sum("fibre_g"), 1)

    @property
    def carbs_g(self) -> float:
        return round(self._sum("carbs_g"), 1)

    @property
    def fat_g(self) -> float:
        return round(self._sum("fat_g"), 1)

    @property
    def kcal(self) -> int:
        return round(self._sum("kcal"))

    @property
    def ingredient_ids(self) -> frozenset[str]:
        return frozenset(i.id for part in self.parts for i in part.ingredients)


@dataclass(frozen=True, slots=True)
class KeptPlate:
    """A plate the person chose or swapped in, kept as it is (rule 1)."""

    main_id: UUID
    side_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True, slots=True)
class PlanRequest:
    dates: tuple[date, ...]
    pantry: Pantry
    goal: Goal = Goal.NONE
    min_plate_protein_g: int | None = None
    cuisines: frozenset[Cuisine] = field(default_factory=frozenset)
    dinner_time: time = DEFAULT_DINNER_TIME
    saved_recipe_ids: frozenset[UUID] = field(default_factory=frozenset)
    use_up_ingredient_ids: frozenset[str] = field(default_factory=frozenset)
    keep: Mapping[date, KeptPlate] = field(default_factory=dict)
    seed: int = 0


@dataclass(frozen=True, slots=True)
class PlanAheadStart:
    """When a wait starts, as a local wall-clock time (rule 11)."""

    starts_at: datetime
    wait_minutes: int
    note: str


@dataclass(frozen=True, slots=True)
class PlannedDay:
    date: date
    plate: Plate
    short_of_target: bool = False
    plan_ahead: PlanAheadStart | None = None
    reuses: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Week:
    days: tuple[PlannedDay, ...]

    def average(self, attribute: str) -> float:
        if not self.days:
            return 0.0
        return round(
            sum(float(getattr(day.plate, attribute)) for day in self.days)
            / len(self.days),
            1,
        )


@dataclass(frozen=True, slots=True)
class Reason:
    kind: ReasonKind
    ingredient_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Alternative:
    day: PlannedDay
    reason: Reason


# ---------------------------------------------------------------- plates


def family(recipe: Recipe) -> int | None:
    cuisine = recipe.tags.cuisine
    return None if cuisine is None else FAMILY_OF.get(cuisine)


def is_carb(recipe: Recipe) -> bool:
    courses = recipe.tags.courses
    if Course.RICE_BREADS in courses:
        return True
    return Course.BREAKFAST in courses and not (
        Course.SIDES in courses or Course.SALADS in courses
    )


def is_fresh_side(recipe: Recipe) -> bool:
    courses = recipe.tags.courses
    return (Course.SIDES in courses or Course.SALADS in courses) and (
        Course.RICE_BREADS not in courses
    )


def plates_for(main: Recipe, by_id: Mapping[UUID, Recipe]) -> tuple[Plate, ...]:
    """Every plate rule 3 allows for this main, best-shaped first.

    `by_id` holds only recipes that pass the food rules, so a pairing that
    breaks them is simply not found.
    """
    home = family(main)
    pairs = [
        by_id[pair]
        for pair in main.tags.pairs_with
        if pair in by_id and pair != main.id and family(by_id[pair]) == home
    ]
    carbs = [] if is_complete(main) else [p for p in pairs if is_carb(p)]
    sides = [p for p in pairs if is_fresh_side(p)]
    if not carbs and not is_complete(main):
        # The region's own carb, or the other one when the food rules
        # remove it (phulka for a gluten-free week).
        regional = EVERYDAY_CARB.get(main.tags.cuisine) if main.tags.cuisine else None
        if regional is not None:
            other = STEAMED_RICE_ID if regional == PHULKA_ID else PHULKA_ID
            carbs = [by_id[i] for i in (regional, other) if i in by_id][:1]
    if Course.RICE_BREADS in main.tags.courses or not carbs:
        return (*(Plate(main=main, side=s) for s in sides), Plate(main=main))
    with_side = tuple(Plate(main=main, carb=c, side=s) for c in carbs for s in sides)
    return with_side + tuple(Plate(main=main, carb=c) for c in carbs)


def is_complete(main: Recipe) -> bool:
    """Rule 3's positive test: the main carries its own carb."""
    return Course.RICE_BREADS in main.tags.courses or any(
        item.category in COMPLETE_CATEGORIES and item.id not in NOT_A_CARB
        for item in main.ingredients
    )


def main_protein(recipe: Recipe) -> MainProtein:
    """Rule 10: the first match, in a fixed order, over the main's ingredients."""
    found: set[MainProtein] = set()
    for item in recipe.ingredients:
        found.add(_protein_of(item))
    for protein in MainProtein:
        if protein in found:
            return protein
    return MainProtein.OTHER


def _protein_of(item: Ingredient) -> MainProtein:
    if item.category == "fish-and-seafood":
        return MainProtein.FISH
    if item.category == "meat-and-poultry":
        is_chicken = item.id.startswith("chicken") or item.id in OTHER_CHICKEN_IDS
        return MainProtein.CHICKEN if is_chicken else MainProtein.MEAT
    if item.id in EGG_IDS:
        return MainProtein.EGG
    if item.id in {"paneer", "chhena"}:
        return MainProtein.PANEER
    if item.category == "tofu-and-plant-proteins":
        return MainProtein.TOFU_SOYA
    if item.category == "dals-and-pulses":
        return MainProtein.DAL
    return MainProtein.OTHER


def carb_kind(plate: Plate) -> str | None:
    """What rule 9 compares day to day: naan, rice, or the carb itself."""
    carb = plate.carb
    if carb is None:
        # A rice main counts against the week's rice too.
        if Course.RICE_BREADS in plate.main.tags.courses and any(
            item.category == "rice-and-grains" and "rice" in item.id
            for item in plate.main.ingredients
        ):
            return "rice"
        return None
    name = carb.name.lower()
    if "naan" in name:
        return "naan"
    if "rice" in name:
        return "rice"
    return str(carb.id)


def perishables(plate: Plate) -> frozenset[str]:
    return frozenset(
        item.id
        for part in plate.parts
        for item in part.ingredients
        if item.category in PERISHABLE_CATEGORIES
        and item.ingredient_class is not IngredientClass.STAPLE
    )


def meets_target(plate: Plate, target: int | None) -> bool:
    return target is None or plate.protein_g >= target


# ---------------------------------------------------------------- scoring


def goal_fit(plate: Plate, goal: Goal) -> bool:
    nutrition = plate.main.nutrition
    if nutrition is None:
        return False
    match goal:
        case Goal.HIGH_PROTEIN:
            return Badge.HIGH_PROTEIN in nutrition.badges
        case Goal.LIGHTER_MEALS:
            return plate.kcal <= LIGHTER_PLATE_KCAL and (
                Badge.HIGH_PROTEIN in nutrition.badges
                or Badge.HIGH_FIBRE in nutrition.badges
            )
        case Goal.BALANCED_CARBS:
            return plate.carbs_g < BALANCED_PLATE_CARBS_G
        case Goal.NONE:
            return False


def pantry_fit(recipe: Recipe, pantry: Pantry) -> float:
    match match_recipe(recipe, pantry):
        case ScoredMatch(match_tenths=tenths):
            # Tenths of a percent, so 1000 is a full match.
            return tenths / 1000
        case AllStaplesMatch():
            return 1.0
        case None:
            return 0.0


def base_score(plate: Plate, request: PlanRequest, weights: Weights = WEIGHTS) -> float:
    """Rule 8 without reuse, which depends on the rest of the week."""
    score = 0.0
    if goal_fit(plate, request.goal):
        score += weights.goal_fit
    score += weights.pantry * pantry_fit(plate.main, request.pantry)
    if any(i.id in request.use_up_ingredient_ids for i in plate.main.ingredients):
        score += weights.use_up
    if plate.main.id in request.saved_recipe_ids:
        score += weights.saved_main
    score += weights.saved_side * sum(
        s.id in request.saved_recipe_ids for s in plate.sides
    )
    if plate.side is not None:
        score += weights.fresh_side
    return score


def reuse_score(
    plate: Plate, others: Iterable[Plate], weights: Weights = WEIGHTS
) -> float:
    shared = plate.perishables & frozenset().union(*(o.perishables for o in others))
    return weights.reuse_each * min(len(shared), weights.reuse_cap)


# ---------------------------------------------------------------- the rules


def wait_start(plate: Plate, on: date, dinner_time: time) -> PlanAheadStart | None:
    """The plate's longest wait, counted back from dinner (rule 11)."""
    waits = [part.plan_ahead for part in plate.parts if part.plan_ahead is not None]
    if not waits:
        return None
    wait = max(waits, key=lambda w: w.wait_minutes)
    dinner = datetime.combine(on, dinner_time)
    return PlanAheadStart(
        starts_at=dinner - timedelta(minutes=wait.wait_minutes),
        wait_minutes=wait.wait_minutes,
        note=wait.note,
    )


def _long_wait_date(plate: Plate, on: date, dinner_time: time) -> date | None:
    start = wait_start(plate, on, dinner_time)
    if start is None or start.wait_minutes < LONG_WAIT_MINUTES:
        return None
    return start.starts_at.date()


def fits(
    plate: Plate,
    index: int,
    slots: Sequence[Plate | None],
    request: PlanRequest,
    *,
    relaxed: bool = False,
) -> bool:
    """Whether `plate` on day `index` keeps rules 9 and 11 with the others.

    `relaxed` keeps only the rules that matter most: no recipe twice and the
    plan-ahead rules. It is for a day no plate fits otherwise.
    """
    others = [(i, p) for i, p in enumerate(slots) if p is not None and i != index]
    neighbours = [p for i, p in others if abs(i - index) == 1]
    if any(p.main.id == plate.main.id for _, p in others):
        return False
    if relaxed:
        return _waits_fit(plate, index, others, request)
    if any(p.protein is plate.protein for p in neighbours):
        return False
    kind = plate.carb_kind
    if kind is not None and any(p.carb_kind == kind for p in neighbours):
        return False
    if plate.side is not None and any(
        p.side is not None and p.side.id == plate.side.id for p in neighbours
    ):
        return False
    every = [p for _, p in others] + [plate]
    kinds = Counter(p.carb_kind for p in every)
    if kinds["naan"] > MAX_NAAN or kinds["rice"] > MAX_RICE:
        return False
    if plate.side is not None and (
        sum(p.side is not None and p.side.id == plate.side.id for p in every)
        > MAX_SAME_SIDE
    ):
        return False
    if not request.cuisines:
        cuisines = Counter(p.main.tags.cuisine for p in every)
        if cuisines[plate.main.tags.cuisine] > MAX_SAME_CUISINE:
            return False
    return _waits_fit(plate, index, others, request)


def _waits_fit(
    plate: Plate,
    index: int,
    others: Sequence[tuple[int, Plate]],
    request: PlanRequest,
) -> bool:
    dates = request.dates
    starts = _long_wait_date(plate, dates[index], request.dinner_time)
    if starts is not None:
        if index == 0:
            return False
        for i, p in others:
            if _long_wait_date(p, dates[i], request.dinner_time) == starts:
                return False
    return True


# ---------------------------------------------------------------- planning


@dataclass(frozen=True, slots=True)
class _Pool:
    """Every plate for the request, scored once, best first."""

    plates: tuple[Plate, ...]
    scores: Mapping[Plate, float]


def candidate_mains(candidates: Iterable[Recipe], request: PlanRequest) -> list[Recipe]:
    return [
        r
        for r in candidates
        if Course.MAINS in r.tags.courses
        and r.nutrition is not None
        and (not request.cuisines or r.tags.cuisine in request.cuisines)
    ]


def _pool(candidates: Sequence[Recipe], request: PlanRequest) -> _Pool:
    by_id = {r.id: r for r in candidates}
    # Only breaks ties and shuffles the week; nothing here is a secret.
    rng = random.Random(request.seed)  # noqa: S311
    plates: list[Plate] = []
    scores: dict[Plate, float] = {}
    # In id order, so the seeded noise lands the same whatever order the
    # repository answered in.
    mains = sorted(candidate_mains(candidates, request), key=lambda r: str(r.id))
    for main in mains:
        for plate in plates_for(main, by_id):
            jitter = rng.random() * WEIGHTS.shuffle_jitter if request.seed else 0.0
            scores[plate] = base_score(plate, request) + jitter
            plates.append(plate)
    plates.sort(key=lambda p: (-scores[p], p.main.name, str(p.main.id)))
    return _Pool(plates=tuple(plates), scores=scores)


def kept_plate(kept: KeptPlate, by_id: Mapping[UUID, Recipe]) -> Plate | None:
    main = by_id.get(kept.main_id)
    if main is None:
        return None
    sides = [by_id[i] for i in kept.side_ids if i in by_id]
    carb = next((s for s in sides if is_carb(s)), None)
    side = next((s for s in sides if s is not carb and is_fresh_side(s)), None)
    return Plate(main=main, carb=carb, side=side)


def _day_choices(pool: _Pool, target: int | None) -> tuple[Plate, ...]:
    """Plates that meet the target, or all of them, closest first, when none do
    (rule 6)."""
    meeting = tuple(p for p in pool.plates if meets_target(p, target))
    if meeting or target is None:
        return meeting
    return _closest(pool)


def _total(slots: Sequence[Plate | None], pool: _Pool) -> float:
    plates = [p for p in slots if p is not None]
    return sum(
        pool.scores.get(p, 0.0) + reuse_score(p, [o for o in plates if o is not p])
        for p in plates
    )


def plan_week(candidates: Sequence[Recipe], request: PlanRequest) -> Week:
    """Rule 12: fill each day greedily, then improve while the total rises."""
    if not 1 <= len(request.dates) <= MAX_DAYS:
        raise ValueError("a plan covers 1 to 7 days")
    by_id = {r.id: r for r in candidates}
    pool = _pool(candidates, request)
    choices = _day_choices(pool, request.min_plate_protein_g)
    slots: list[Plate | None] = [None] * len(request.dates)
    fixed: set[int] = set()
    for index, day in enumerate(request.dates):
        kept = request.keep.get(day)
        plate = kept_plate(kept, by_id) if kept is not None else None
        if plate is not None:
            slots[index] = plate
            fixed.add(index)

    for index in range(len(slots)):
        if index in fixed:
            continue
        slots[index] = _best_for(index, slots, choices, pool, request)

    for _ in range(IMPROVE_ROUNDS):
        if not _improve(slots, fixed, choices, pool, request):
            break

    return Week(days=_planned_days(slots, request))


def _best_for(
    index: int,
    slots: Sequence[Plate | None],
    choices: Sequence[Plate],
    pool: _Pool,
    request: PlanRequest,
) -> Plate | None:
    target = request.min_plate_protein_g
    others = [p for i, p in enumerate(slots) if p is not None and i != index]
    best: Plate | None = None
    best_score = float("-inf")
    for plate in choices[: SHORTLIST * 4]:
        if not meets_target(plate, target) or not fits(plate, index, slots, request):
            continue
        score = pool.scores[plate] + reuse_score(plate, others)
        if score > best_score:
            best, best_score = plate, score
    if best is not None:
        return best
    for plate in choices[SHORTLIST * 4 :]:
        if meets_target(plate, target) and fits(plate, index, slots, request):
            return plate
    # Rule 6: no plate that meets the target is left for this day, so the
    # one with the most protein, score only breaking ties. Only then keep
    # just the rules that matter most rather than leave the day empty
    # (rule 9), in the same order.
    closest = _closest(pool)
    for plate in closest:
        if fits(plate, index, slots, request):
            return plate
    meeting = [p for p in choices if meets_target(p, target)]
    for plate in (*meeting, *closest):
        if fits(plate, index, slots, request, relaxed=True):
            return plate
    return None


def _keeps_target(plate: Plate, original: Plate | None, target: int | None) -> bool:
    """An improvement may raise the score, never a day's protein standing:
    a day that meets the target keeps meeting it, and a short day never gets
    less protein (rule 6)."""
    if original is None or target is None:
        return True
    if meets_target(original, target):
        return meets_target(plate, target)
    return plate.protein_g >= original.protein_g


def _closest(pool: _Pool) -> tuple[Plate, ...]:
    """Every plate, most protein first: the fallback when the target runs out."""
    return tuple(sorted(pool.plates, key=lambda p: (-p.protein_g, -pool.scores[p])))


def _improve(
    slots: list[Plate | None],
    fixed: set[int],
    choices: Sequence[Plate],
    pool: _Pool,
    request: PlanRequest,
) -> bool:
    """One round: try each day's shortlist and each swap of two days."""
    improved = False
    free = [i for i in range(len(slots)) if i not in fixed]
    for index in free:
        current = _total(slots, pool)
        original = slots[index]
        for plate in choices[:SHORTLIST]:
            if plate is original or not _keeps_target(
                plate, original, request.min_plate_protein_g
            ):
                continue
            slots[index] = None
            if not fits(plate, index, slots, request):
                slots[index] = original
                continue
            slots[index] = plate
            total = _total(slots, pool)
            if total > current + 1e-9:
                current, original, improved = total, plate, True
            else:
                slots[index] = original
    for a in free:
        for b in free:
            if b <= a:
                continue
            current = _total(slots, pool)
            slots[a], slots[b] = slots[b], slots[a]
            ok = all(
                slots[i] is None or fits(slots[i], i, slots, request)  # type: ignore[arg-type]
                for i in (a, b)
            )
            if ok and _total(slots, pool) > current + 1e-9:
                improved = True
            else:
                slots[a], slots[b] = slots[b], slots[a]
    return improved


def _planned_days(
    slots: Sequence[Plate | None], request: PlanRequest
) -> tuple[PlannedDay, ...]:
    days: list[PlannedDay] = []
    seen: set[str] = set()
    for on, plate in zip(request.dates, slots, strict=True):
        if plate is None:
            continue
        own = plate.perishables
        days.append(
            PlannedDay(
                date=on,
                plate=plate,
                short_of_target=not meets_target(plate, request.min_plate_protein_g),
                plan_ahead=wait_start(plate, on, request.dinner_time),
                reuses=tuple(sorted(own & seen)),
            )
        )
        seen |= own
    return tuple(days)


# ---------------------------------------------------------------- swaps


def alternatives(
    candidates: Sequence[Recipe],
    request: PlanRequest,
    week: Mapping[date, Plate],
    on: date,
    part: SwapPart,
) -> tuple[Alternative, ...]:
    """Rule 2: three swaps for one day, each with one reason."""
    if on not in request.dates:
        raise ValueError("the day to swap is not in the plan")
    index = request.dates.index(on)
    current = week.get(on)
    slots: list[Plate | None] = [week.get(d) for d in request.dates]
    slots[index] = None
    pool = _pool(candidates, request)
    choices = _day_choices(pool, request.min_plate_protein_g)
    by_id = {r.id: r for r in candidates}

    if part is SwapPart.SIDE and current is not None:
        main = by_id.get(current.main.id, current.main)
        options: Iterable[Plate] = plates_for(main, by_id)
    elif part is SwapPart.MAIN and current is not None:
        options = [
            p
            for p in choices
            if p.main.id != current.main.id and _same_sides(p, current)
        ] or [p for p in choices if p.main.id != current.main.id]
    else:
        options = [
            p for p in choices if current is None or p.main.id != current.main.id
        ]

    others = [p for p in slots if p is not None]
    ranked = sorted(
        (p for p in options if p != current and fits(p, index, slots, request)),
        key=lambda p: (
            -(pool.scores.get(p, base_score(p, request)) + reuse_score(p, others)),
            p.main.name,
        ),
    )
    picked: list[Alternative] = []
    used_mains: set[UUID] = set()
    for plate in ranked:
        if part is not SwapPart.SIDE and plate.main.id in used_mains:
            continue
        used_mains.add(plate.main.id)
        slots[index] = plate
        day = _planned_days(
            [p if i == index else None for i, p in enumerate(slots)], request
        )[0]
        picked.append(Alternative(day=day, reason=_reason(plate, others, request)))
        if len(picked) == ALTERNATIVES:
            break
    return tuple(picked)


def _same_sides(plate: Plate, current: Plate) -> bool:
    return plate.carb_kind == current.carb_kind


def _reason(plate: Plate, others: Sequence[Plate], request: PlanRequest) -> Reason:
    bought = frozenset().union(*(o.perishables for o in others)) - request.pantry.have
    shared = plate.perishables & bought
    if shared:
        return Reason(ReasonKind.REUSES, tuple(sorted(shared)))
    week_ids = frozenset().union(*(o.ingredient_ids for o in others))
    to_buy = sorted(
        {
            item.id
            for part in plate.parts
            for item in part.ingredients
            if item.ingredient_class is not IngredientClass.STAPLE
            and item.id not in request.pantry.have
            and item.id not in week_ids
        }
    )
    if not to_buy:
        return Reason(ReasonKind.IN_KITCHEN)
    return Reason(ReasonKind.BUY, tuple(to_buy))


def with_days(request: PlanRequest, dates: Sequence[date]) -> PlanRequest:
    return replace(request, dates=tuple(dates))
