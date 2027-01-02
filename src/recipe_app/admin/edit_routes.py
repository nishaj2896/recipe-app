"""The admin's write API: drafts, changesets, checks and reviewer ticks
(ADR-0028 phase 2, part 2), and the request to publish (phase 3a). Nothing
here publishes: the publisher job does, after checking everything again.

Every write must come from the admin's own pages: the browser's `Origin`
header must be the admin's address and the body JSON. Access signs people in
with a cookie, so without this check another site could make a signed-in
browser send a write (cross-site request forgery). A JSON body from another
origin also needs a CORS preflight, which the admin never answers.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field

from recipe_app.admin.access import SERVICE_ID, Person, Role
from recipe_app.admin.answers import recipe_answers
from recipe_app.admin.checks import (
    Draft,
    IngredientDraft,
    check_draft,
    ingredient_impact,
)
from recipe_app.admin.edit_common import EDITORS, WRITERS, EditError, need
from recipe_app.admin.editing import ChangesetDetail, ChangesetRow, Editing
from recipe_app.admin.ingredient_drafts import validate_shape
from recipe_app.admin.store import AdminStore
from recipe_app.infra.documents import digest

logger = logging.getLogger(__name__)

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def same_origin(request: Request) -> None:
    if request.method not in WRITE_METHODS:
        return
    expected: str = request.app.state.public_origin
    origin = request.headers.get("origin")
    # A script signed in with a service token (ADR-0028 rule 4) sends no
    # Origin and no cookie; a browser always sends an Origin on a write.
    script = (
        origin is None
        and "cookie" not in request.headers
        and SERVICE_ID.fullmatch(_person(request).email) is not None
    )
    if origin != expected and not script:
        raise HTTPException(403, "Writes come only from the admin's own pages.")
    if request.method != "DELETE" and not request.headers.get(
        "content-type", ""
    ).startswith("application/json"):
        raise HTTPException(415, "Send JSON.")


router = APIRouter(prefix="/api", dependencies=[Depends(same_origin)])


def _person(request: Request) -> Person:
    person: Person = request.scope["state"]["person"]
    return person


def _editing(request: Request) -> Editing:
    editing: Editing = request.app.state.editing
    return editing


def _store(request: Request) -> AdminStore:
    store: AdminStore = request.app.state.store
    return store


async def _allowed(request: Request, roles: frozenset[Role], doing: str) -> None:
    need(_person(request), roles, doing)


async def _do(call: Any) -> Any:
    try:
        return await call
    except EditError as error:
        raise HTTPException(error.status, error.reason) from error


# --------------------------------------------------------------------------
# shapes


class DraftOut(BaseModel):
    recipe_id: UUID
    version: int
    based_on: int
    status: str
    author: str
    created_at: datetime
    document: dict[str, Any]
    changeset_id: UUID | None
    published_version: int
    carried: dict[str, Any] | None = None


class CarryOut(BaseModel):
    """Where each side's edits land when a draft is carried (admin.carry);
    places are field names or "steps.5" (list items count from 1)."""

    mine: list[str]
    theirs: list[str]
    both: list[str]
    # Each conflict's places and the published value there (admin.carry).
    conflicts: list[dict[str, Any]]


class CarriedOut(CarryOut):
    version: int


class VersionCreatedOut(BaseModel):
    version: int


class SavedOut(BaseModel):
    sha256: str


class DocumentIn(BaseModel):
    document: dict[str, Any]


class PreviewIn(BaseModel):
    recipe_id: UUID
    document: dict[str, Any]


class TitleIn(BaseModel):
    title: str = Field(max_length=200)


class RecipeIn(BaseModel):
    recipe_id: UUID


class TickIn(BaseModel):
    line: str = Field("", max_length=400)
    # A group at once: every recipe an ingredient change reaches the same way.
    lines: list[Annotated[str, Field(max_length=400)]] = Field(
        default_factory=list, max_length=2000
    )
    reason: str = Field("", max_length=600)


class IngredientDraftOut(BaseModel):
    ingredient_id: str
    version: int
    based_on: int
    status: str
    author: str
    created_at: datetime
    document: dict[str, Any]
    changeset_id: UUID | None
    published_version: int


# Ingredient ids are published slugs (ADR-0001).
IngredientId = Annotated[str, Path(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=64)]


class IngredientIn(BaseModel):
    ingredient_id: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=64)


class IngredientPreviewIn(IngredientIn):
    document: dict[str, Any]


class ChangesetOut(BaseModel):
    id: UUID
    title: str
    status: str
    author: str
    created_at: datetime
    updated_at: datetime
    submitted_at: datetime | None
    checked_at: datetime | None
    recipe_count: int
    ingredient_count: int = 0
    passed: bool | None  # None until checked
    looser: int
    stricter: int


class TickOut(BaseModel):
    line: str
    actor: str
    at: datetime
    reason: str


class PublishRequestOut(BaseModel):
    id: UUID
    requested_by: str
    requested_at: datetime
    reason: str
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    outcome: str | None
    publish_counter: int | None


class PublishIn(BaseModel):
    reason: str = Field("", max_length=600)


class ChangesetDetailOut(ChangesetOut):
    report: dict[str, Any] | None
    report_current: bool
    drafts: list[DraftOut]
    ticks: list[TickOut]
    requests: list[PublishRequestOut]
    publishing_on: bool
    ingredients: list[IngredientDraftOut] = []
    ingredient_publishing_on: bool = False


class CreatedOut(BaseModel):
    id: UUID


def _summary(row: ChangesetRow) -> dict[str, Any]:
    report = row.report or {}
    recipes = report.get("recipes", [])
    return {
        "id": row.id,
        "title": row.title,
        "status": row.status,
        "author": row.author,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "submitted_at": row.submitted_at,
        "checked_at": row.checked_at,
        "recipe_count": row.recipe_count,
        "ingredient_count": row.ingredient_count,
        "passed": report.get("passed") if row.report is not None else None,
        "looser": len(report.get("looser_lines", [])),
        "stricter": sum(
            len(r.get("stricter", [])) for r in [*recipes, *report.get("affected", [])]
        ),
    }


def _detail(found: ChangesetDetail) -> ChangesetDetailOut:
    return ChangesetDetailOut(
        **_summary(found.changeset),
        report=dict(found.changeset.report) if found.changeset.report else None,
        report_current=found.report_current,
        drafts=[DraftOut(**vars_of(d)) for d in found.drafts],
        ticks=[TickOut(**vars_of(t)) for t in found.ticks],
        requests=[PublishRequestOut(**vars_of(r)) for r in found.requests],
        publishing_on=found.publishing_on,
        ingredients=[IngredientDraftOut(**vars_of(i)) for i in found.ingredients],
        ingredient_publishing_on=found.ingredient_publishing_on,
    )


def vars_of(row: Any) -> dict[str, Any]:
    return {name: getattr(row, name) for name in row.__slots__}


# --------------------------------------------------------------------------
# drafts


@router.get("/recipes/{recipe_id}/draft", response_model=DraftOut | None)
async def get_draft(request: Request, recipe_id: UUID) -> DraftOut | None:
    found = await _editing(request).draft_of(recipe_id)
    return DraftOut(**vars_of(found)) if found else None


@router.post("/recipes/{recipe_id}/draft", response_model=VersionCreatedOut)
async def start_draft(request: Request, recipe_id: UUID) -> VersionCreatedOut:
    version = await _do(_editing(request).start_draft(_person(request), recipe_id))
    return VersionCreatedOut(version=version)


@router.put("/recipes/{recipe_id}/draft/{version}", response_model=SavedOut)
async def save_draft(
    request: Request, recipe_id: UUID, version: int, body: DocumentIn
) -> SavedOut:
    sha = await _do(
        _editing(request).save_draft(
            _person(request), recipe_id, version, body.document
        )
    )
    return SavedOut(sha256=sha)


@router.delete("/recipes/{recipe_id}/draft/{version}", status_code=204)
async def discard_draft(request: Request, recipe_id: UUID, version: int) -> None:
    await _do(_editing(request).discard_draft(_person(request), recipe_id, version))


@router.get("/recipes/{recipe_id}/draft/{version}/carry", response_model=CarryOut)
async def preview_carry(request: Request, recipe_id: UUID, version: int) -> CarryOut:
    found = await _do(_editing(request).preview_carry(recipe_id, version))
    return CarryOut(
        mine=found.mine,
        theirs=found.theirs,
        both=found.both,
        conflicts=found.conflicts,
    )


@router.post("/recipes/{recipe_id}/draft/{version}/carry", response_model=CarriedOut)
async def carry_draft(request: Request, recipe_id: UUID, version: int) -> CarriedOut:
    new, found = await _do(
        _editing(request).carry_draft(_person(request), recipe_id, version)
    )
    return CarriedOut(
        version=new,
        mine=found.mine,
        theirs=found.theirs,
        both=found.both,
        conflicts=found.conflicts,
    )


@router.post("/recipes/{recipe_id}/draft/{version}/carry/checked", status_code=204)
async def check_carry(request: Request, recipe_id: UUID, version: int) -> None:
    """Someone looked at every place a carry left in conflict; the draft
    can be submitted now (Editing.submit refuses until then)."""
    await _do(_editing(request).check_carry(_person(request), recipe_id, version))


@router.post("/preview")
async def preview(request: Request, body: PreviewIn) -> dict[str, Any]:
    """Checks as you type: the loader, the content rules and the food-safety
    diff on one unsaved document. The whole-book check waits for the
    changeset check, as it reads every recipe."""
    await _do(_allowed(request, EDITORS, "edit recipes"))
    store = _store(request)
    head = await store.head(body.recipe_id)
    if head is None:
        raise HTTPException(404, "There is no such recipe.")
    published = await store.document(body.recipe_id, head["published_version"])
    if published is None:
        raise HTTPException(409, "The published version is missing.")
    state = await store.state()
    draft = Draft(
        recipe_id=str(body.recipe_id),
        version=0,
        sha256=digest(body.document),
        document=body.document,
        based_on_sha256=digest(published),
        based_on_document=published,
    )
    entry = check_draft(draft, state.catalog, state.nutrition)
    # The answers the app would give, for the editor's "Food rules if
    # published" panel.
    entry["answers"] = (
        recipe_answers(body.document, state.catalog, state.nutrition)
        if entry["load_error"] is None
        else None
    )
    return entry


# --------------------------------------------------------------------------
# ingredient drafts (ADR-0028 phase 3b)


@router.get(
    "/ingredients/{ingredient_id}/draft", response_model=IngredientDraftOut | None
)
async def get_ingredient_draft(
    request: Request, ingredient_id: IngredientId
) -> IngredientDraftOut | None:
    found = await _editing(request).ingredients.draft_of(ingredient_id)
    return IngredientDraftOut(**vars_of(found)) if found else None


@router.post("/ingredients/{ingredient_id}/draft", response_model=VersionCreatedOut)
async def start_ingredient_draft(
    request: Request, ingredient_id: IngredientId
) -> VersionCreatedOut:
    version = await _do(
        _editing(request).ingredients.start(_person(request), ingredient_id)
    )
    return VersionCreatedOut(version=version)


@router.put("/ingredients/{ingredient_id}/draft/{version}", response_model=SavedOut)
async def save_ingredient_draft(
    request: Request, ingredient_id: IngredientId, version: int, body: DocumentIn
) -> SavedOut:
    sha = await _do(
        _editing(request).ingredients.save(
            _person(request), ingredient_id, version, body.document
        )
    )
    return SavedOut(sha256=sha)


@router.delete("/ingredients/{ingredient_id}/draft/{version}", status_code=204)
async def discard_ingredient_draft(
    request: Request, ingredient_id: IngredientId, version: int
) -> None:
    await _do(
        _editing(request).ingredients.discard(_person(request), ingredient_id, version)
    )


@router.post("/ingredients/preview")
async def preview_ingredient(
    request: Request, body: IngredientPreviewIn
) -> dict[str, Any]:
    """What an unsaved ingredient change does to every recipe that uses it,
    for the editor's "What this changes" panel. Submit runs the full check."""
    await _do(_preview_allowed(request, body))
    store = _store(request)
    state = await store.state()
    found = next(
        (i for i in state.documents.ingredients if i.id == body.ingredient_id), None
    )
    if found is None:
        raise HTTPException(404, "There is no such ingredient.")
    sha = digest(body.document)
    key = (state.counter, body.ingredient_id, sha)
    if (cached := _PREVIEWS.get(key)) is not None:
        return cached
    draft = IngredientDraft(
        ingredient_id=body.ingredient_id,
        version=0,
        sha256=sha,
        document=body.document,
        based_on_sha256=digest(found.document),
        based_on_document=found.document,
    )
    # Up to a few seconds of parsing for the most used ingredients (salt is
    # in 1,710 recipes): off the event loop, and only a couple at a time, so
    # a fast typist can't pile up threads.
    async with _PREVIEW_SLOTS:
        if (cached := _PREVIEWS.get(key)) is not None:
            return cached
        impact = await asyncio.to_thread(
            ingredient_impact, draft, state.documents, state.catalog, state.nutrition
        )
    _PREVIEWS[key] = impact
    while len(_PREVIEWS) > PREVIEW_CACHE:
        _PREVIEWS.pop(next(iter(_PREVIEWS)))
    return impact


async def _preview_allowed(request: Request, body: IngredientPreviewIn) -> None:
    need(_person(request), WRITERS, "edit ingredients")
    validate_shape(body.ingredient_id, body.document)


# The ingredient previews in flight, and the last few answers: the same
# draft (say, after a save or a revisit) isn't read again. Keyed on the
# published state too, so a publish makes every entry stale.
PREVIEW_SLOTS = 2
PREVIEW_CACHE = 64
_PREVIEW_SLOTS = asyncio.Semaphore(PREVIEW_SLOTS)
_PREVIEWS: dict[tuple[int, str, str], dict[str, Any]] = {}


# --------------------------------------------------------------------------
# changesets


@router.get("/changesets", response_model=list[ChangesetOut])
async def changesets(
    request: Request,
    status: Annotated[
        str, Query(pattern="^(open|submitted|withdrawn|published|all)$")
    ] = "open",
) -> list[ChangesetOut]:
    rows = await _editing(request).changesets(None if status == "all" else status)
    return [ChangesetOut(**_summary(row)) for row in rows]


@router.post("/changesets", response_model=CreatedOut)
async def open_changeset(request: Request, body: TitleIn) -> CreatedOut:
    found = await _do(_editing(request).open_changeset(_person(request), body.title))
    return CreatedOut(id=found)


@router.get("/changesets/{changeset}", response_model=ChangesetDetailOut)
async def changeset_detail(request: Request, changeset: UUID) -> ChangesetDetailOut:
    return _detail(await _do(_editing(request).detail(changeset)))


@router.patch("/changesets/{changeset}", status_code=204)
async def rename(request: Request, changeset: UUID, body: TitleIn) -> None:
    await _do(_editing(request).rename(_person(request), changeset, body.title))


@router.post("/changesets/{changeset}/recipes", status_code=204)
async def add_recipe(request: Request, changeset: UUID, body: RecipeIn) -> None:
    await _do(_editing(request).add_recipe(_person(request), changeset, body.recipe_id))


@router.delete("/changesets/{changeset}/recipes/{recipe_id}", status_code=204)
async def remove_recipe(request: Request, changeset: UUID, recipe_id: UUID) -> None:
    await _do(_editing(request).remove_recipe(_person(request), changeset, recipe_id))


@router.post("/changesets/{changeset}/ingredients", status_code=204)
async def add_ingredient(request: Request, changeset: UUID, body: IngredientIn) -> None:
    await _do(
        _editing(request).ingredients.add(
            _person(request), changeset, body.ingredient_id
        )
    )


@router.delete("/changesets/{changeset}/ingredients/{ingredient_id}", status_code=204)
async def remove_ingredient(
    request: Request, changeset: UUID, ingredient_id: IngredientId
) -> None:
    await _do(
        _editing(request).ingredients.remove(_person(request), changeset, ingredient_id)
    )


@router.post("/changesets/{changeset}/check", response_model=ChangesetDetailOut)
async def check(request: Request, changeset: UUID) -> ChangesetDetailOut:
    return _detail(await _do(_editing(request).check(_person(request), changeset)))


@router.post("/changesets/{changeset}/submit", response_model=ChangesetDetailOut)
async def submit(request: Request, changeset: UUID) -> ChangesetDetailOut:
    return _detail(await _do(_editing(request).submit(_person(request), changeset)))


@router.post("/changesets/{changeset}/carry", response_model=CreatedOut)
async def carry_changeset(request: Request, changeset: UUID) -> CreatedOut:
    found = await _do(_editing(request).carry_changeset(_person(request), changeset))
    return CreatedOut(id=found)


@router.post("/changesets/{changeset}/withdraw", status_code=204)
async def withdraw(request: Request, changeset: UUID) -> None:
    await _do(_editing(request).withdraw(_person(request), changeset))


@router.post("/changesets/{changeset}/ticks", response_model=ChangesetDetailOut)
async def tick(request: Request, changeset: UUID, body: TickIn) -> ChangesetDetailOut:
    return _detail(
        await _do(
            _editing(request).tick(
                _person(request),
                changeset,
                body.line if body.line else body.lines,
                body.reason,
            )
        )
    )


@router.post("/changesets/{changeset}/publish", response_model=ChangesetDetailOut)
async def request_publish(
    request: Request, changeset: UUID, body: PublishIn
) -> ChangesetDetailOut:
    """Ask the publisher job to publish; it checks everything again itself."""
    found = await _do(
        _editing(request).request_publish(_person(request), changeset, body.reason)
    )
    start: Callable[[], None] | None = request.app.state.start_publisher
    if start is not None:
        try:
            await asyncio.to_thread(start)
        except Exception:
            # The request is stored either way: pressing Publish again, or the
            # run after the next deploy, picks it up.
            logger.warning("could not start the publisher job", exc_info=True)
    return _detail(found)
