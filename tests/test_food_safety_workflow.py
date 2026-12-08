"""The food-safety gate's label handling (ADR-0026 rule 2).

The gate runs in a job that never executes pull request code, so it can't
import a helper. Its verdict is a pure shell function between `decide:begin`
and `decide:end`; these tests cut it out and run it against cases.
"""

import subprocess
import textwrap
from pathlib import Path

import pytest

WORKFLOW = Path(__file__).resolve().parent.parent / ".github/workflows/food-safety.yml"
A = "a" * 16
B = "b" * 16
GUARDED = ".github/workflows/food-safety.yml"


def _gate() -> str:
    """The workflow text from the gate job on (it is the last job)."""
    text = WORKFLOW.read_text()
    return text[text.index("\n  gate:\n") :]


def _decide_function() -> str:
    gate = _gate()
    start = gate.index("# decide:begin")
    end = gate.index("# decide:end")
    return textwrap.dedent(gate[start:end])


def run(function: str, *facts: str) -> str:
    script = _decide_function() + f'\n{function} "$@"'
    done = subprocess.run(  # noqa: S603
        ["/bin/bash", "-c", script, function, *facts],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


@pytest.mark.parametrize(
    ("needs_person", "labelled", "newer", "guarded", "previous", "digest", "verdict"),
    [
        # Nothing looser, nothing guarded.
        ("false", "false", "false", "", "", A, "pass"),
        # Looser change, no label yet.
        ("true", "false", "false", "", "", A, "fail"),
        # Label given after the push: confirmed.
        ("true", "true", "true", "", A, A, "pass"),
        # Label from before the push, same looser lines: still covers them.
        ("true", "true", "false", "", A, A, "pass"),
        # Label for push A, push B changed the looser lines; on ANY event
        # (the push run may have been cancelled by a later label event).
        ("true", "true", "false", "", A, B, "remove"),
        # Guarded files changed since the label.
        ("true", "true", "false", GUARDED, A, A, "remove"),
        # Guarded files, label given after the push.
        ("true", "true", "true", GUARDED, A, B, "pass"),
        # No earlier report to compare against (a fork PR never has one):
        # a label older than the push can't be shown to cover it.
        ("true", "true", "false", "", "", A, "remove"),
    ],
)
def test_the_verdict(
    needs_person: str,
    labelled: str,
    newer: str,
    guarded: str,
    previous: str,
    digest: str,
    verdict: str,
) -> None:
    facts = (needs_person, labelled, newer, guarded, previous, digest)
    assert run("decide", *facts) == verdict


PUSH = "2026-12-08T09:00:00Z"


@pytest.mark.parametrize(
    ("action", "event_label", "labelled_at", "pushed_at", "newer"),
    [
        ("synchronize", "", "2026-12-08T08:00:00Z", PUSH, "false"),
        ("synchronize", "", "2026-12-08T09:30:00Z", PUSH, "true"),
        # Another label's event after the push: the label's own time decides.
        ("labeled", "wip", "2026-12-08T08:00:00Z", PUSH, "false"),
        # The safety-reviewed label event itself, even at the same second.
        ("labeled", "safety-reviewed", PUSH, PUSH, "true"),
        # No push time found: never newer.
        ("reopened", "", "2026-12-08T09:30:00Z", "", "false"),
        ("synchronize", "", "", PUSH, "false"),
    ],
)
def test_the_label_age(
    action: str, event_label: str, labelled_at: str, pushed_at: str, newer: str
) -> None:
    assert run("label_is_newer", action, event_label, labelled_at, pushed_at) == newer


def test_nothing_trusts_the_event_labels_or_action_for_removal() -> None:
    gate = _gate()
    # A re-run replays the original event, labels and all.
    assert "pull_request.labels" not in WORKFLOW.read_text()
    assert "/issues/${PR}/labels?" in gate
    assert '"$ACTION" = "synchronize"' not in gate


def test_a_run_for_an_older_head_changes_nothing() -> None:
    gate = _gate()
    check = gate.index('if [ "$head" != "$EVENT_HEAD" ]; then')
    assert check < gate.index("-X DELETE")
    assert check < gate.index("-X PATCH")
    assert check < gate.index("-X POST")


def test_the_push_time_is_not_the_committer_date() -> None:
    gate = _gate()
    assert "/check-suites" in gate
    assert "updated_at" not in gate
