"""data/recipes is frozen once recipes live in the database (ADR-0028 phase 3a).

From the flip, recipes change only through the admin's changesets and the
publisher, and `db sync` no longer reads data/recipes. A pull request that
edits a recipe file would change nothing in production, so it fails here:
make the change in the admin instead. The files stay, unchanged, until
phase 4 removes data/ from this repository; the mirror (stovekin-recipes)
holds what is published.
"""

import hashlib

from tests.domain.factories import DATA_DIR

# SHA-256 over every recipe file's name and bytes, in name order, as main
# held them at the flip.
FROZEN = "bbd011b931277fc39768e3505667e7d99a56b2b66be5af33cbef66a4c75e151d"


def recipes_digest() -> str:
    total = hashlib.sha256()
    for path in sorted((DATA_DIR / "recipes").glob("*.toml")):
        total.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return total.hexdigest()


def test_recipe_files_are_frozen() -> None:
    assert recipes_digest() == FROZEN, (
        "data/recipes changed, but recipes live in the database now "
        "(ADR-0028 phase 3a): make recipe changes in the admin "
        "(admin.stovekin.app), and photo changes with "
        "`scripts/photos.py apply`."
    )
