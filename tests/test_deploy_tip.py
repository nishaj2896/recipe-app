"""When a Deploy API run may go on after main moved past it (ADR-0026 rule 4)."""

import json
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


def test_the_script_covers_every_path_that_starts_a_deploy() -> None:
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


def test_a_file_renamed_out_of_a_deploy_path_counts(tmp_path: Path) -> None:
    """The compare API gives a renamed file's old name only as
    previous_filename; the script must read it."""
    compare = {
        "status": "ahead",
        "files": [
            {
                "filename": "docs/archive/old.toml",
                "previous_filename": "data/recipes/old.toml",
                "status": "renamed",
            }
        ],
    }
    gh = tmp_path / "gh"
    gh.write_text(
        "#!/usr/bin/env bash\n"
        'case "$2" in\n'
        "  */commits/main) echo tip ;;\n"
        f"  */compare/*) echo '{json.dumps(compare)}' ;;\n"
        "esac\n"
    )
    gh.chmod(0o755)
    done = subprocess.run(  # noqa: S603
        ["/bin/bash", str(SCRIPT)],
        env={
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "GITHUB_REPOSITORY": "o/r",
            "GITHUB_SHA": "old",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1, done.stdout + done.stderr
    assert "stops here" in done.stdout
