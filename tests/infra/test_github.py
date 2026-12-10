"""Starting the after-publish backup workflow."""

import json
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from recipe_app.infra import github

WORKFLOWS = Path(__file__).parents[2] / ".github" / "workflows"


class Answer:
    def __init__(self, status: int) -> None:
        self.status = status

    def __enter__(self) -> "Answer":
        return self

    def __exit__(self, *_: object) -> None:
        return None


def test_it_starts_the_workflow_with_the_publish_counter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[Any] = []

    def urlopen(request: Any, timeout: float) -> Answer:
        sent.append(request)
        return Answer(204)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    github.start_backup("token", 7)

    [request] = sent
    assert request.full_url == (
        "https://api.github.com/repos/nishaj2896/recipe-app/actions/workflows/"
        "publish-backup.yml/dispatches"
    )
    assert request.get_method() == "POST"
    assert json.loads(request.data) == {"ref": "main", "inputs": {"publish": "7"}}
    assert request.get_header("Authorization") == "Bearer token"


def test_another_answer_than_204_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: Answer(200))
    with pytest.raises(github.DispatchError):
        github.start_backup("token", 7)


def test_the_workflow_it_starts_takes_that_input() -> None:
    text = (WORKFLOWS / github.WORKFLOW).read_text()
    assert "  workflow_dispatch:\n    inputs:\n      publish:\n" in text
    assert "    environment: backup\n" in text
