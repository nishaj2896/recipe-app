"""The v1 routes. Each one validates, calls the service and translates."""

from dataclasses import dataclass
from datetime import date, time
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from recipe_app.api import presenters
from recipe_app.api.catalog_watch import CatalogWatch
from recipe_app.api.photos import PhotoLinks
from recipe_app.api.problems import (
    RecipeNotFoundError,
    not_ready,
    problem_responses,
)
from recipe_app.api.readiness import draining
from recipe_app.api.schemas import (
    AppConfig,
    FindQuery,
    FoundRecipes,
    Health,
    IngredientsResponse,
    KeepPlate,
    Labels,
    PlanAlternatives,
    PlanAlternativesRequest,
    PlanWeekRequest,
    Ready,
    RecipeDetail,
    RecipeSummaries,
    SearchRequest,
    SearchResponse,
    StaplesResponse,
    WeekPlan,
)
from recipe_app.domain.planner import KeptPlate
from recipe_app.domain.ranking import SearchFilters
from recipe_app.services.plans import PlanQuery
from recipe_app.services.search import RecipeService, SearchQuery

JSON = "application/json"
# Recipe search results change only with a sync (ADR-0012 rule 10).
FIND_CACHE_CONTROL = "public, max-age=300"
# Saved recipes asked for in one request (ADR-0019 rule 2).
MAX_SUMMARY_IDS = 50
# Store it, but ask before reusing it: a changed catalog is seen on the next load.
CATALOG_CACHE_CONTROL = "public, no-cache"
# Phones and HTTP caches may keep an answer up to 5 minutes, so a changed
# minimum reaches phones within about 5 minutes (stovekin-mobile ADR-0010).
# The api Worker does not cache it at the edge; every miss reaches the API.
APP_CONFIG_CACHE_CONTROL = "public, max-age=300"
# Labels change only with an API deploy; a phone asks again after 5 minutes
# and the ETag makes that a 304 unless they changed (ADR-0025).
LABELS_CACHE_CONTROL = "public, max-age=300"
IF_NONE_MATCH_DOC = {
    "parameters": [
        {
            "name": "If-None-Match",
            "in": "header",
            "required": False,
            "schema": {"type": "string"},
            "description": "The ETag from the last response; 304 if unchanged.",
        }
    ]
}


@dataclass(frozen=True, slots=True)
class CachedBody:
    """A response serialized once at startup, so every pod sends the same ETag."""

    body: bytes
    etag: str


async def _fresh(request: Request) -> None:
    # After an ingredient publish, the catalog reloads within 15 s (rule 6).
    watch: CatalogWatch | None = getattr(request.app.state, "catalog_watch", None)
    if watch is not None:
        await watch.fresh()


async def get_service(request: Request) -> RecipeService:
    await _fresh(request)
    service: RecipeService = request.app.state.service
    return service


async def get_ingredients_body(request: Request) -> CachedBody:
    await _fresh(request)
    body: CachedBody = request.app.state.ingredients_body
    return body


def get_app_config_body(request: Request) -> CachedBody:
    body: CachedBody = request.app.state.app_config_body
    return body


def get_labels_body(request: Request) -> CachedBody:
    body: CachedBody = request.app.state.labels_body
    return body


async def get_staples_body(request: Request) -> CachedBody:
    await _fresh(request)
    body: CachedBody = request.app.state.staples_body
    return body


Service = Annotated[RecipeService, Depends(get_service)]


def get_photos(request: Request) -> PhotoLinks:
    photos: PhotoLinks = request.app.state.photos
    return photos


Photos = Annotated[PhotoLinks, Depends(get_photos)]

router = APIRouter(prefix="/api/v1")
health_router = APIRouter()


@router.post(
    "/recipes/search",
    tags=["recipes"],
    response_model=SearchResponse,
    responses=problem_responses(413, 422, 500, 503),
)
async def search_recipes(
    request: SearchRequest, service: Service, photos: Photos
) -> SearchResponse:
    """One swipe deck. Follow `next_cursor`, unchanged, for the next deck."""
    result = await service.search(
        SearchQuery(
            ingredient_ids=request.ingredient_ids,
            excluded_staples=request.excluded_staples,
            diet=request.diet,
            max_total_minutes=request.max_total_minutes,
            hidden_recipe_ids=frozenset(request.hidden_recipe_ids),
            limit=request.limit,
            cursor=request.cursor,
            min_total_minutes=request.min_total_minutes,
            jain=request.jain,
            avoid_allergens=frozenset(request.avoid_allergens),
            avoid_ingredient_ids=frozenset(request.avoid_ingredient_ids),
            courses=frozenset(request.courses),
            moods=frozenset(request.moods),
            weather=frozenset(request.weather),
            high_protein=request.high_protein,
            high_fibre=request.high_fibre,
            no_onion_garlic=request.no_onion_garlic,
            halal=request.halal,
            lighter_carbs=request.lighter_carbs,
            iron_rich=request.iron_rich,
        )
    )
    return presenters.search_response(result, photos)


@router.post(
    "/plans/week",
    tags=["plans"],
    response_model=WeekPlan,
    responses=problem_responses(413, 422, 500, 503),
)
async def plan_week(
    request: PlanWeekRequest, service: Service, photos: Photos
) -> WeekPlan:
    """A week of dinner plates (ADR-0023). Send another `seed` to shuffle."""
    week = await service.plans.week(_plan_query(request))
    return presenters.week_plan(week, photos)


@router.post(
    "/plans/alternatives",
    tags=["plans"],
    response_model=PlanAlternatives,
    responses=problem_responses(413, 422, 500, 503),
)
async def plan_alternatives(
    request: PlanAlternativesRequest, service: Service, photos: Photos
) -> PlanAlternatives:
    """Up to three swaps for one day, each with its reason (ADR-0023 rule 2)."""
    found = await service.plans.alternatives(
        _plan_query(request),
        on=request.date,
        part=request.part,
        week=_kept(request.week),
    )
    return presenters.plan_alternatives(found, photos)


def _plan_query(request: PlanWeekRequest) -> PlanQuery:
    hours, minutes = request.dinner_time.split(":")
    return PlanQuery(
        days=request.days,
        ingredient_ids=request.ingredient_ids,
        excluded_staples=request.excluded_staples,
        diet=request.diet,
        jain=request.jain,
        avoid_allergens=frozenset(request.avoid_allergens),
        avoid_ingredient_ids=frozenset(request.avoid_ingredient_ids),
        no_onion_garlic=request.no_onion_garlic,
        halal=request.halal,
        hidden_recipe_ids=frozenset(request.hidden_recipe_ids),
        goal=request.goal,
        min_plate_protein_g=request.min_plate_protein_g,
        cuisines=frozenset(request.cuisines),
        dinner_time=time(int(hours), int(minutes)),
        saved_recipe_ids=frozenset(request.saved_recipe_ids),
        use_up_ingredient_ids=frozenset(request.use_up_ingredient_ids),
        keep=_kept(request.keep),
        seed=request.seed,
    )


def _kept(plates: list[KeepPlate]) -> dict[date, KeptPlate]:
    return {
        plate.date: KeptPlate(main_id=plate.main_id, side_ids=tuple(plate.side_ids))
        for plate in plates
    }


@router.get(
    "/recipes",
    tags=["recipes"],
    response_model=FoundRecipes,
    responses=problem_responses(422, 500, 503),
)
async def find_recipes(
    service: Service,
    photos: Photos,
    response: Response,
    params: Annotated[FindQuery, Query()],
) -> FoundRecipes:
    """Recipes by name, other name, ingredient or cuisine, best match first.

    Food rules never hide a result: every recipe can be found. With food
    rules, the recipes that keep them come first (ADR-0012 rule 17), and
    each result says whether it does and carries its allergens and Jain flag.
    """
    found = await service.find(
        params.q,
        limit=params.limit,
        offset=params.offset,
        rules=(
            SearchFilters(
                diet=params.diet,
                jain=params.jain,
                avoid_allergens=frozenset(params.avoid_allergens),
                avoid_ingredient_ids=frozenset(params.avoid_ingredient_ids),
                no_onion_garlic=params.no_onion_garlic,
                halal=params.halal,
            )
            if params.any()
            else None
        ),
    )
    response.headers["Cache-Control"] = FIND_CACHE_CONTROL
    return presenters.found_recipes(found, photos)


@router.get(
    "/recipes/cards",
    tags=["recipes"],
    response_model=RecipeSummaries,
    responses=problem_responses(422, 500, 503),
)
async def recipe_cards(
    service: Service,
    photos: Photos,
    response: Response,
    ids: Annotated[list[UUID], Query(min_length=1, max_length=MAX_SUMMARY_IDS)],
) -> RecipeSummaries:
    """Saved recipes by id, for the cookbook (ADR-0019). Repeat `ids` for each
    one, up to 50 a request. Ids with no recipe are left out of `results`."""
    summaries = await service.summaries(ids)
    # Changes only with a sync, like recipe search.
    response.headers["Cache-Control"] = FIND_CACHE_CONTROL
    return presenters.recipe_summaries(summaries, photos)


@router.api_route(
    "/recipes/search",
    methods=["GET", "HEAD", "PUT", "PATCH", "DELETE"],
    include_in_schema=False,
)
async def search_wrong_method() -> None:
    """Without this, GET /recipes/search matches /recipes/{recipe_id}: a 422."""
    raise StarletteHTTPException(405, headers={"Allow": "POST"})


@router.get(
    "/recipes/{recipe_id}",
    tags=["recipes"],
    response_model=RecipeDetail,
    responses=problem_responses(404, 422, 500, 503),
)
async def get_recipe(recipe_id: UUID, service: Service, photos: Photos) -> RecipeDetail:
    detail = await service.get_detail(recipe_id)
    if detail is None:
        raise RecipeNotFoundError(recipe_id)
    return presenters.recipe_detail(detail, photos)


@router.get(
    "/ingredients",
    tags=["catalog"],
    response_model=IngredientsResponse,
    responses={304: {"description": "Not Modified"}, **problem_responses(500)},
    openapi_extra=IF_NONE_MATCH_DOC,
)
async def list_ingredients(
    request: Request, cached: Annotated[CachedBody, Depends(get_ingredients_body)]
) -> Response:
    """Every live ingredient for the picker. Send `If-None-Match` on every load."""
    return _cached_response(cached, request.headers.get("if-none-match"))


@router.get(
    "/staples",
    tags=["catalog"],
    response_model=StaplesResponse,
    responses={304: {"description": "Not Modified"}, **problem_responses(500)},
    openapi_extra=IF_NONE_MATCH_DOC,
)
async def list_staples(
    request: Request, cached: Annotated[CachedBody, Depends(get_staples_body)]
) -> Response:
    """Live staples by kind, then category, for the staples screen."""
    return _cached_response(cached, request.headers.get("if-none-match"))


@router.get(
    "/app-config",
    tags=["app"],
    response_model=AppConfig,
    responses={304: {"description": "Not Modified"}, **problem_responses(500)},
    openapi_extra=IF_NONE_MATCH_DOC,
)
async def get_app_config(
    request: Request, cached: Annotated[CachedBody, Depends(get_app_config_body)]
) -> Response:
    """Build gates and feature switches for the mobile app (stovekin-mobile
    ADR-0010 rule 10). The app ignores this when it can't reach it."""
    return _cached_response(
        cached, request.headers.get("if-none-match"), APP_CONFIG_CACHE_CONTROL
    )


@health_router.get(
    "/healthz", tags=["ops"], response_model=Health, responses=problem_responses(500)
)
async def healthz() -> Health:
    """Liveness: the process answers. Never asks the database (ADR-0014 rule 1)."""
    return Health(status="ok")


@health_router.get(
    "/readyz",
    tags=["ops"],
    response_model=Ready,
    responses=problem_responses(500, 503),
)
async def readyz() -> Ready | JSONResponse:
    """Readiness: send this instance new requests? 503 once it is shutting
    down. Never asks the database (ADR-0014 rule 1)."""
    if draining():
        return not_ready()
    return Ready(status="ready")


def _cached_response(
    cached: CachedBody,
    if_none_match: str | None,
    cache_control: str = CATALOG_CACHE_CONTROL,
) -> Response:
    # Read from the raw headers, not a Header() parameter: no header value can
    # fail validation, so these routes have no 422 to document.
    headers = {"ETag": cached.etag, "Cache-Control": cache_control}
    if if_none_match is not None and _matches(if_none_match, cached.etag):
        return Response(status_code=304, headers=headers)
    return Response(content=cached.body, media_type=JSON, headers=headers)


def _matches(if_none_match: str, etag: str) -> bool:
    """RFC 9110 weak comparison, which If-None-Match uses."""
    if if_none_match.strip() == "*":
        return True
    candidates = (tag.strip().removeprefix("W/") for tag in if_none_match.split(","))
    return etag in candidates


@router.get(
    "/labels",
    tags=["app"],
    response_model=Labels,
    responses={304: {"description": "Not Modified"}, **problem_responses(500)},
    openapi_extra=IF_NONE_MATCH_DOC,
)
async def get_labels(
    request: Request, cached: Annotated[CachedBody, Depends(get_labels_body)]
) -> Response:
    """The words for every fixed list, in display order (ADR-0025). Both apps
    keep a bundled copy for when this can't be reached."""
    return _cached_response(
        cached, request.headers.get("if-none-match"), LABELS_CACHE_CONTROL
    )
