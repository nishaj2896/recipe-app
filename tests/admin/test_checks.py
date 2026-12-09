"""The check a changeset gets when it is submitted (ADR-0028 rule 3)."""

import copy
from typing import Any

import pytest

from recipe_app.admin.checks import Draft, check_changeset
from recipe_app.domain.catalog import IngredientCatalog
from recipe_app.domain.nutrition import NutritionTables
from recipe_app.infra.data import load_nutrition
from recipe_app.infra.documents import Documents, digest, load_documents
from tests.domain.factories import DATA_DIR

CATALOG_HASH = "c" * 64


@pytest.fixture(scope="module")
def documents() -> Documents:
    return load_documents(DATA_DIR)


@pytest.fixture(scope="module")
def nutrition() -> NutritionTables:
    return load_nutrition(DATA_DIR)


def published(documents: Documents, name: str) -> tuple[str, dict[str, Any]]:
    found = next(r for r in documents.recipes if r.document["name"] == name)
    return found.id, copy.deepcopy(dict(found.document))


def draft(documents: Documents, name: str, edit: Any = None, version: int = 2) -> Draft:
    recipe_id, before = published(documents, name)
    after = copy.deepcopy(before)
    if edit:
        edit(after)
    return Draft(
        recipe_id=recipe_id,
        version=version,
        sha256=digest(after),
        document=after,
        based_on_sha256=digest(before),
        based_on_document=before,
    )


def check(
    documents: Documents,
    catalog: IngredientCatalog,
    nutrition: NutritionTables,
    *drafts: Draft,
) -> Any:
    return check_changeset(drafts, documents, catalog, nutrition, CATALOG_HASH)


def coconut_oil_upma(document: dict[str, Any]) -> None:
    for item in document["ingredients"]:
        if item["id"] == "ghee":
            item["id"] = "coconut-oil"
    document["steps"] = [s.replace("ghee", "coconut oil") for s in document["steps"]]


def test_an_unchanged_draft_passes_with_nothing_to_tick(
    documents: Documents, real_catalog: IngredientCatalog, nutrition: NutritionTables
) -> None:
    checked = check(
        documents, real_catalog, nutrition, draft(documents, "Carrot Poriyal")
    )
    assert checked.passed
    assert checked.report["book_problems"] == []
    assert checked.report["looser_lines"] == []
    [entry] = checked.report["recipes"]
    assert entry["name"] == "Carrot Poriyal"
    assert (entry["load_error"], entry["problems"]) == (None, [])


def test_a_looser_change_lists_a_line_for_each_answer(
    documents: Documents, real_catalog: IngredientCatalog, nutrition: NutritionTables
) -> None:
    upma = draft(documents, "Vegetable Upma", coconut_oil_upma)
    checked = check(documents, real_catalog, nutrition, upma)

    assert checked.passed
    assert checked.report["looser_lines"] == [
        f"{upma.recipe_id}:no longer lists dairy",
        f"{upma.recipe_id}:now vegan (was vegetarian)",
    ]


def test_a_stricter_change_needs_no_tick(
    documents: Documents, real_catalog: IngredientCatalog, nutrition: NutritionTables
) -> None:
    def add_cashews(document: dict[str, Any]) -> None:
        document["ingredients"].insert(
            1, {"id": "cashews", "amount": 10, "unit": "piece"}
        )
        document["steps"][3] = document["steps"][3].replace(
            "Add the curry leaves", "Add the cashews and curry leaves"
        )

    checked = check(
        documents, real_catalog, nutrition, draft(documents, "Semiya Upma", add_cashews)
    )
    assert checked.passed
    assert checked.report["looser_lines"] == []
    [entry] = checked.report["recipes"]
    assert entry["stricter"] == ["now lists tree-nuts"]


def test_any_edit_clears_the_ticks(
    documents: Documents, real_catalog: IngredientCatalog, nutrition: NutritionTables
) -> None:
    """The looser lines can read the same after an edit; the digest still
    moves, so a tick given before the edit no longer counts."""
    first = draft(documents, "Vegetable Upma", coconut_oil_upma)

    def also_more_peas(document: dict[str, Any]) -> None:
        coconut_oil_upma(document)
        document["ingredients"][4]["amount"] = 0.5

    second = draft(documents, "Vegetable Upma", also_more_peas)
    a = check(documents, real_catalog, nutrition, first)
    b = check(documents, real_catalog, nutrition, second)
    again = check(documents, real_catalog, nutrition, first)

    assert a.report["looser_lines"] == b.report["looser_lines"]
    assert a.looser_digest != b.looser_digest
    assert a.checked_hash != b.checked_hash
    assert (again.checked_hash, again.looser_digest) == (
        a.checked_hash,
        a.looser_digest,
    )


def test_a_content_rule_stops_the_changeset(
    documents: Documents, real_catalog: IngredientCatalog, nutrition: NutritionTables
) -> None:
    def add_lemon(document: dict[str, Any]) -> None:
        document["ingredients"].append({"id": "lemon", "amount": 0.5, "unit": "medium"})

    checked = check(
        documents,
        real_catalog,
        nutrition,
        draft(documents, "Carrot Poriyal", add_lemon),
    )
    assert not checked.passed
    [entry] = checked.report["recipes"]
    assert entry["problems"] == [
        {"rule": "unused", "message": "Lemon isn't used in any step."}
    ]


def test_a_draft_that_does_not_load_says_why(
    documents: Documents, real_catalog: IngredientCatalog, nutrition: NutritionTables
) -> None:
    def unknown(document: dict[str, Any]) -> None:
        document["ingredients"][0]["id"] = "unobtainium"

    checked = check(
        documents, real_catalog, nutrition, draft(documents, "Carrot Poriyal", unknown)
    )
    assert not checked.passed
    [entry] = checked.report["recipes"]
    assert "unobtainium" in entry["load_error"]


@pytest.mark.parametrize(
    ("edit", "says"),
    [
        (lambda d: d.update(name="Vegetable Upma"), "Vegetable Upma"),
        (
            lambda d: d.update(pairs_with=["01a188e6-0000-7000-8000-000000000000"]),
            "01a188e6-0000-7000-8000-000000000000",
        ),
    ],
)
def test_the_whole_book_is_checked_with_the_draft_in_place(
    documents: Documents,
    real_catalog: IngredientCatalog,
    nutrition: NutritionTables,
    edit: Any,
    says: str,
) -> None:
    checked = check(
        documents, real_catalog, nutrition, draft(documents, "Carrot Poriyal", edit)
    )
    assert not checked.passed
    assert any(
        says.lower() in problem.lower() for problem in checked.report["book_problems"]
    )


def test_a_draft_of_a_recipe_that_is_not_published_fails(
    documents: Documents, real_catalog: IngredientCatalog, nutrition: NutritionTables
) -> None:
    known = draft(documents, "Carrot Poriyal")
    stranger = Draft(
        recipe_id="01a188e6-0000-7000-8000-000000000001",
        version=1,
        sha256=known.sha256,
        document=known.document,
        based_on_sha256=known.based_on_sha256,
        based_on_document=known.based_on_document,
    )
    checked = check(documents, real_catalog, nutrition, stranger)
    assert not checked.passed
    assert checked.report["book_problems"] == [
        "recipe 01a188e6-0000-7000-8000-000000000001 is not a published recipe"
    ]
