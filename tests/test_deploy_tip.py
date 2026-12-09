"""When a Deploy API run may go on after main moved past it (ADR-0026 rule 4)."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "deploy-tip.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "deploy.yml"


def deployable(*files: str) -> bool:
    done = subprocess.run(  # noqa: S603
        ["/bin/bash", str(SCRIPT), "--deployable"],
        input="".join(f"{f}\n" for f in files),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode in (0, 1), done.stderr
    return done.returncode == 0


def workflow_paths() -> list[str]:
    text = WORKFLOW.read_text()
    block = text[text.index("    paths:\n") : text.index("  workflow_dispatch:")]
    return re.findall(r'^\s+- "([^"]+)"$', block, flags=re.MULTILINE)


def test_the_script_knows_every_path_that_starts_a_deploy() -> None:
    paths = workflow_paths()
    assert len(paths) >= 10
    for path in paths:
        example = path.replace("**", "a/b.py")
        assert deployable(example), path


@pytest.mark.parametrize(
    "files",
    [
        ("docs/adr/0028-recipes-live-in-postgres.md",),
        ("README.md", "web/src/App.tsx", ".github/workflows/ci.yml"),
        ("tests/test_x.py", "scripts/photos.py"),
        ("data",),  # a file named like the folder is not in it
        (),
    ],
)
def test_changes_that_start_no_deploy(files: tuple[str, ...]) -> None:
    assert not deployable(*files)


@pytest.mark.parametrize(
    "files",
    [
        ("docs/a.md", "data/recipes/thai.toml"),
        ("src/recipe_app/api/app.py",),
        ("migrations/versions/x.py",),
        ("uv.lock",),
        (".github/workflows/deploy.yml",),
    ],
)
def test_changes_that_start_a_deploy(files: tuple[str, ...]) -> None:
    assert deployable(*files)
