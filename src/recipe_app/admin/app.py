"""The admin API (ADR-0028 rule 5): reads here, writes in edit_routes.py.

Every route but /healthz and /readyz sits behind the Cloudflare Access check, and every
response carries the API's strict security headers and `no-store`, since
pages show unpublished work once drafts exist.
"""

import csv
import io
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from pydantic import BaseModel
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from recipe_app.admin.access import AccessCheck, AccessVerifier, Person, Role, team_keys
from recipe_app.admin.answers import compare_answers, recipe_answers
from recipe_app.admin.catalog_routes import router as catalog_router
from recipe_app.admin.diff import diff_documents
from recipe_app.admin.edit_common import WRITERS
from recipe_app.admin.edit_routes import router as edit_router
from recipe_app.admin.editing import Editing
from recipe_app.admin.pages import add_pages
from recipe_app.admin.settings import AdminSettings
from recipe_app.admin.store import MAX_PAGE, AdminStore, AuditRow
from recipe_app.api.headers import SecurityHeaders
from recipe_app.api.origin import OriginLock
from recipe_app.domain.nutrition import NutritionError
from recipe_app.domain.recipe import RecipeError
from recipe_app.domain.units import Unit
from recipe_app.infra.database import EngineLimits, create_engine
from recipe_app.infra.serving import start_job

# --------------------------------------------------------------------------
# response shapes


class MeOut(BaseModel):
    email: str
    role: str
    can_edit: bool  # may write drafts and changesets


class TotalsOut(BaseModel):
    recipes: int
    drafts: int
    ingredients: int
    last_publish: datetime | None
    last_actor: str | None
    read_only: bool  # True until recipes publish from here (the switch from Git)


class RecipeSummaryOut(BaseModel):
    id: UUID
    name: str
    cuisine: str | None
    courses: list[str]
    pairs_with: list[str]  # names, in the file's order
    version: int
    status: str
    published_at: datetime | None
    publisher: str | None
    photo: str | None


class RecipePageOut(BaseModel):
    total: int
    recipes: list[RecipeSummaryOut]


class VersionOut(BaseModel):
    version: int
    status: str
    sha256: str
    based_on: int | None
    author: str
    created_at: datetime
    publisher: str | None
    published_at: datetime | None


class AnswersOut(BaseModel):
    diet: str
    allergens: list[str]
    gluten_free: bool
    jain: bool
    halal: bool
    onion_garlic: bool
    badges: list[str]
    iron_rich: bool
    photo: str | None


class RecipeOut(BaseModel):
    id: UUID
    file: str
    position: int
    status: str
    published_version: int
    version: int  # the version shown
    document: dict[str, Any]
    ingredient_names: dict[str, str]  # catalog id -> name, for this document
    pair_names: dict[str, str]  # recipe id -> name
    answers: AnswersOut | None  # None when the version no longer parses
    answers_problem: str | None
    versions: list[VersionOut]


class FieldChangeOut(BaseModel):
    field: str
    old: Any
    new: Any


class SafetyOut(BaseModel):
    looser: list[str]
    stricter: list[str]
    notes: list[str]


class CompareOut(BaseModel):
    id: UUID
    old_version: int
    new_version: int
    changes: list[FieldChangeOut]
    old_answers: AnswersOut | None
    new_answers: AnswersOut | None
    safety: SafetyOut | None  # None when either version no longer parses


# --------------------------------------------------------------------------
# routes

router = APIRouter(prefix="/api")


def _store(request: Request) -> AdminStore:
    store: AdminStore = request.app.state.store
    return store


@router.get("/me", response_model=MeOut)
async def me(request: Request) -> MeOut:
    person: Person = request.scope["state"]["person"]
    return MeOut(
        email=person.email, role=person.role.value, can_edit=person.role in WRITERS
    )


@router.get("/totals", response_model=TotalsOut)
async def totals(request: Request) -> TotalsOut:
    found = await _store(request).totals()
    return TotalsOut(
        recipes=found.recipes,
        drafts=found.drafts,
        ingredients=found.ingredients,
        last_publish=found.last_publish,
        last_actor=found.last_actor,
        read_only=not found.publishing_on,
    )


class CatalogItemOut(BaseModel):
    id: str
    name: str
    diet: str
    allergens: list[str]
    jain: bool
    search_terms: list[str]
    units: list[str]  # units with a known weight, best first for the picker


class CatalogOut(BaseModel):
    units: list[str]  # every unit the loader accepts
    ingredients: list[CatalogItemOut]


@router.get("/ingredients", response_model=CatalogOut)
async def ingredients(request: Request) -> CatalogOut:
    """The published catalog, for the editor's ingredient picker. Retired
    ingredients are left out: a draft can't add one."""
    state = await _store(request).state()
    units: dict[str, list[str]] = {}
    for ingredient_id, unit in state.nutrition.weights:
        units.setdefault(ingredient_id, []).append(unit.value)
    return CatalogOut(
        units=[unit.value for unit in Unit],
        ingredients=[
            CatalogItemOut(
                id=item.id,
                name=item.name,
                diet=item.diet.value,
                allergens=[a.value for a in item.allergens],
                jain=item.jain,
                search_terms=list(item.search_terms),
                units=sorted(units.get(item.id, [])),
            )
            for item in sorted(state.catalog.by_id.values(), key=lambda i: i.name)
            if not item.retired
        ],
    )


# A name search in the publish log matches at most this many recipes.
LOG_SEARCH_LIMIT = 200


class LogRecipeOut(BaseModel):
    id: UUID
    name: str
    version: int


class LogEntryOut(BaseModel):
    counter: int
    at: datetime
    actor: str
    recipe_count: int
    ingredient_count: int
    changeset_id: UUID | None
    changeset_title: str | None
    recipes: list[LogRecipeOut]


@router.get("/publish-log", response_model=list[LogEntryOut])
async def publish_log(
    request: Request,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 50,
    before: Annotated[int | None, Query(ge=1)] = None,
    recipe: Annotated[str, Query(max_length=100)] = "",
    source: Annotated[str | None, Query(pattern="^(changeset|git)$")] = None,
) -> list[LogEntryOut]:
    store = _store(request)
    state = await store.state()
    wanted = None
    if recipe.strip():
        needle = recipe.strip().casefold()
        wanted = [
            UUID(key) for key, name in state.names.items() if needle in name.casefold()
        ][:LOG_SEARCH_LIMIT]
    rows = await store.publish_log(
        limit=limit, before=before, recipes=wanted, source=source
    )
    return [
        LogEntryOut(
            counter=row.counter,
            at=row.at,
            actor=row.actor,
            recipe_count=row.recipe_count,
            ingredient_count=row.ingredient_count,
            changeset_id=row.changeset_id,
            changeset_title=row.changeset_title,
            recipes=[
                LogRecipeOut(
                    id=recipe, name=state.names.get(str(recipe), str(recipe)), version=v
                )
                for recipe, v in row.sample
            ],
        )
        for row in rows
    ]


# The audit log's actions, as the editing code and publish_changeset() write
# them; the filter accepts only these.
AUDIT_ACTIONS = (
    "import",
    "start draft",
    "save draft",
    "discard draft",
    "carry draft",
    "check carry",
    "open",
    "rename",
    "add recipe",
    "remove recipe",
    "add ingredient",
    "remove ingredient",
    "check",
    "submit",
    "withdraw",
    "confirm looser line",
    "request publish",
    "retry publish",
    "publish",
)
# One CSV download holds at most this many lines.
AUDIT_CSV_LIMIT = 10_000


class AuditEntryOut(BaseModel):
    id: int
    at: datetime
    actor: str
    action: str
    entity: str
    entity_id: str
    name: str  # the recipe, ingredient or changeset, as a person reads it
    version: int | None
    before_sha256: str | None
    after_sha256: str | None
    changeset_id: str | None
    changeset_title: str | None
    detail: dict[str, Any]


class AuditFilters(BaseModel):
    person: str | None = None
    action: str | None = None
    entity: str | None = None
    q: str = ""
    days: int | None = None


def _owner_only(request: Request) -> None:
    """The audit log is the owner's to read (ADR-0028, roles table)."""
    person: Person = request.scope["state"]["person"]
    if person.role != Role.OWNER:
        raise HTTPException(403, f"Your role ({person.role}) can't read the audit log.")


async def _audit_rows(
    request: Request, filters: AuditFilters, *, limit: int, before: int | None
) -> list[AuditEntryOut]:
    _owner_only(request)
    store = _store(request)
    state = await store.state()
    wanted: list[str] | None = None
    needle = filters.q.strip().casefold()
    if needle:
        # Every match, not a capped list: at most every recipe and ingredient
        # (a few thousand ids), so no line is left out without a sign.
        wanted = [k for k, n in state.names.items() if needle in n.casefold()]
        wanted += [
            k for k, n in state.ingredient_names.items() if needle in n.casefold()
        ]
        wanted += await store.changesets_titled(filters.q.strip(), LOG_SEARCH_LIMIT)
    since = (
        datetime.now(UTC) - timedelta(days=filters.days)
        if filters.days is not None
        else None
    )
    rows = await store.audit_log(
        limit=limit,
        before=before,
        actor=filters.person or None,
        actions=[filters.action] if filters.action else None,
        entity=filters.entity or None,
        entity_ids=wanted,
        since=since,
    )

    def name(row: AuditRow) -> str:
        if row.entity == "recipe":
            return state.names.get(row.entity_id, row.entity_id)
        if row.entity == "ingredient":
            return state.ingredient_names.get(row.entity_id, row.entity_id)
        return row.changeset_title or row.entity_id

    return [
        AuditEntryOut(
            id=row.id,
            at=row.at,
            actor=row.actor,
            action=row.action,
            entity=row.entity,
            entity_id=row.entity_id,
            name=name(row),
            version=row.version,
            before_sha256=row.before_sha256,
            after_sha256=row.after_sha256,
            changeset_id=(
                row.entity_id
                if row.entity == "changeset"
                else (
                    str(row.detail["changeset"]) if "changeset" in row.detail else None
                )
            ),
            changeset_title=row.changeset_title,
            detail=dict(row.detail),
        )
        for row in rows
    ]


def _audit_filters(
    person: Annotated[str | None, Query(max_length=320)] = None,
    action: Annotated[str | None, Query(max_length=40)] = None,
    entity: Annotated[
        str | None, Query(pattern="^(recipe|ingredient|changeset)$")
    ] = None,
    q: Annotated[str, Query(max_length=100)] = "",
    days: Annotated[int | None, Query(ge=1, le=3660)] = None,
) -> AuditFilters:
    if action and action not in AUDIT_ACTIONS:
        raise HTTPException(422, "Unknown action.")
    return AuditFilters(person=person, action=action, entity=entity, q=q, days=days)


@router.get("/audit-log", response_model=list[AuditEntryOut])
async def audit_log(
    request: Request,
    filters: Annotated[AuditFilters, Depends(_audit_filters)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 50,
    before: Annotated[int | None, Query(ge=1)] = None,
) -> list[AuditEntryOut]:
    return await _audit_rows(request, filters, limit=limit, before=before)


class AuditPeopleOut(BaseModel):
    people: list[str]
    actions: list[str]


@router.get("/audit-log/filters", response_model=AuditPeopleOut)
async def audit_filters(request: Request) -> AuditPeopleOut:
    _owner_only(request)
    return AuditPeopleOut(
        people=await _store(request).audit_actors(), actions=list(AUDIT_ACTIONS)
    )


def _csv_cell(value: str) -> str:
    """A cell a spreadsheet won't run: no leading =, +, - or @ (CSV injection)."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


@router.get("/audit-log.csv")
async def audit_csv(
    request: Request,
    filters: Annotated[AuditFilters, Depends(_audit_filters)],
) -> Response:
    rows = await _audit_rows(request, filters, limit=AUDIT_CSV_LIMIT + 1, before=None)
    if len(rows) > AUDIT_CSV_LIMIT:
        # A cut-off audit export that looks whole is worse than none.
        raise HTTPException(
            422,
            f"More than {AUDIT_CSV_LIMIT:,} lines match. Narrow the filters "
            "(a person, an action or a shorter period) and download again.",
        )
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        [
            "id",
            "at",
            "actor",
            "action",
            "entity",
            "id_or_slug",
            "name",
            "version",
            "changeset",
            "before_sha256",
            "after_sha256",
            "detail",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                row.id,
                row.at.isoformat(),
                _csv_cell(row.actor),
                row.action,
                row.entity,
                _csv_cell(row.entity_id),
                _csv_cell(row.name),
                "" if row.version is None else row.version,
                _csv_cell(row.changeset_title or ""),
                row.before_sha256 or "",
                row.after_sha256 or "",
                _csv_cell(json.dumps(row.detail, ensure_ascii=False, sort_keys=True)),
            ]
        )
    return Response(
        out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="audit-log.csv"'},
    )


@router.get("/recipes", response_model=RecipePageOut)
async def recipes(
    request: Request,
    q: Annotated[str, Query(max_length=100)] = "",
    cuisine: Annotated[str | None, Query(max_length=40)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> RecipePageOut:
    store = _store(request)
    state = await store.state()
    rows, total = await store.recipes(
        query=q, cuisine=cuisine, limit=limit, offset=offset
    )
    return RecipePageOut(
        total=total,
        recipes=[
            RecipeSummaryOut(
                id=row.id,
                name=row.name,
                cuisine=row.cuisine,
                courses=list(row.courses),
                pairs_with=[state.names.get(p, p) for p in row.pairs_with],
                version=row.version,
                status=row.status,
                published_at=row.published_at,
                publisher=row.publisher,
                photo=row.photo,
            )
            for row in rows
        ],
    )


@router.get("/recipes/{recipe_id}", response_model=RecipeOut)
async def recipe(
    request: Request,
    recipe_id: UUID,
    version: Annotated[int | None, Query(ge=1)] = None,
) -> RecipeOut:
    store = _store(request)
    head = await store.head(recipe_id)
    if head is None:
        raise HTTPException(404, "no such recipe")
    shown = version or head["published_version"]
    document = await store.document(recipe_id, shown)
    if document is None:
        raise HTTPException(404, "no such version")
    state = await store.state()
    answers, problem = _answers(document, state)
    return RecipeOut(
        id=recipe_id,
        file=head["file"],
        position=head["position"],
        status=head["status"],
        published_version=head["published_version"],
        version=shown,
        document=dict(document),
        ingredient_names={
            item["id"]: state.ingredient_names.get(item["id"], item["id"])
            for item in document.get("ingredients", [])
        },
        pair_names={p: state.names.get(p, p) for p in document.get("pairs_with", [])},
        answers=answers,
        answers_problem=problem,
        versions=[VersionOut(**vars_of(v)) for v in await store.versions(recipe_id)],
    )


@router.get("/recipes/{recipe_id}/compare", response_model=CompareOut)
async def compare(
    request: Request,
    recipe_id: UUID,
    old: Annotated[int, Query(ge=1, alias="from")],
    new: Annotated[int, Query(ge=1, alias="to")],
) -> CompareOut:
    store = _store(request)
    before = await store.document(recipe_id, old)
    after = await store.document(recipe_id, new)
    if before is None or after is None:
        raise HTTPException(404, "no such version")
    state = await store.state()
    old_answers, _ = _answers(before, state)
    new_answers, _ = _answers(after, state)
    safety = None
    if old_answers and new_answers:
        change = compare_answers(old_answers.model_dump(), new_answers.model_dump())
        safety = SafetyOut(
            looser=change.looser, stricter=change.stricter, notes=change.notes
        )
    return CompareOut(
        id=recipe_id,
        old_version=old,
        new_version=new,
        changes=[
            FieldChangeOut(field=c.field, old=c.old, new=c.new)
            for c in diff_documents(before, after)
        ],
        old_answers=old_answers,
        new_answers=new_answers,
        safety=safety,
    )


def vars_of(row: Any) -> dict[str, Any]:
    return {name: getattr(row, name) for name in row.__slots__}


def _answers(document: Any, state: Any) -> tuple[AnswersOut | None, str | None]:
    try:
        found = recipe_answers(document, state.catalog, state.nutrition)
    except (RecipeError, NutritionError, KeyError, TypeError) as error:
        # An old version can name an ingredient the catalog has since changed,
        # or miss a field a later schema requires.
        return None, str(error)[:500]
    found.pop("name")
    return AnswersOut(**found), None


async def healthz() -> dict[str, str]:
    return {"status": "ok"}


# --------------------------------------------------------------------------
# the app


def create_admin_app(
    store: AdminStore,
    verifier: AccessVerifier,
    screens: Path | None = None,
    origin_keys: tuple[bytes, ...] = (),
    public_origin: str = "https://admin.stovekin.app",
    start_publisher: Callable[[], None] | None = None,
) -> Any:
    """The ASGI app: security headers, then the origin lock (only the admin
    Worker gets through; /healthz and /readyz are open for Cloud Run's probes), then the
    Access check, then the routes. The service always passes `origin_keys`;
    tests that exercise only the inner layers leave it empty.

    `screens` is the built web/admin app; without it only the API is served
    (local development runs the screens from Vite instead).
    """

    app = FastAPI(
        title="Stovekin recipe admin",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.store = store
    app.state.editing = Editing(store)
    # Writes must come from pages served at this address (edit_routes.py).
    app.state.public_origin = public_origin
    # Starts the publisher job after a publish request; None in development.
    app.state.start_publisher = start_publisher
    app.include_router(router)
    app.include_router(catalog_router)
    app.include_router(edit_router)
    app.add_api_route("/healthz", healthz, methods=["GET"])
    # Cloud Run reserves /healthz on its public URL; checks from outside use this.
    app.add_api_route("/readyz", healthz, methods=["GET"])
    if screens is not None:
        add_pages(app, screens)  # last: its catch-all must not hide a route

    inner: Any = AccessCheck(app, verifier)
    if origin_keys:
        inner = OriginLock(inner, origin_keys)
    return NoStore(SecurityHeaders(inner))


class NoStore:
    """`Cache-Control: no-store` on every response, refusals included, unless
    the response set its own (hashed assets are cached privately)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_no_store(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("Cache-Control", "no-store")
            await send(message)

        await self.app(scope, receive, send_no_store)


def build_admin_app() -> Any:
    """uvicorn's factory: settings from the environment, keys from Cloudflare."""
    settings = AdminSettings.from_env()
    # Two connections an instance, one more under a burst: one instance stays
    # well inside recipe_admin's CONNECTION LIMIT 5, even mid-rollout.
    limits = EngineLimits(
        connect_timeout=6,
        pool_timeout=5,
        statement_timeout=5,
        pool_size=2,
        max_overflow=1,
    )
    engine = create_engine(settings.url, limits)
    verifier = AccessVerifier(
        team_domain=settings.access_team_domain,
        audience=settings.access_audience,
        roles=settings.roles,
        key_for=team_keys(settings.access_team_domain),
    )
    return create_admin_app(
        AdminStore(engine),
        verifier,
        settings.screens,
        settings.origin_keys,
        settings.public_origin,
        partial(start_job, settings.publisher_job) if settings.publisher_job else None,
    )
