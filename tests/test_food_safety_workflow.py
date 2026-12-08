"""The food-safety gate's label handling (ADR-0026 rule 2).

The gate's shell runs in a job that never executes pull request code, so it
can't call a tested helper. These checks pin the parts that went wrong.
"""

from pathlib import Path

WORKFLOW = Path(__file__).resolve().parent.parent / ".github/workflows/food-safety.yml"


def _gate_script() -> str:
    """The workflow text from the gate job on (it is the last job)."""
    text = WORKFLOW.read_text()
    return text[text.index("\n  gate:\n") :]


def test_the_label_is_read_live_not_from_the_event() -> None:
    # A re-run replays the original event, labels and all.
    assert "pull_request.labels" not in WORKFLOW.read_text()
    assert "/issues/${PR}/labels" in _gate_script()


def test_a_label_added_after_the_push_is_never_removed() -> None:
    script = _gate_script()
    assert "/issues/${PR}/events" in script
    removal = script.index('-X DELETE "${api}/issues/${PR}/labels/safety-reviewed"')
    assert 'label_is_newer" != "true"' in script[:removal]


def test_the_digest_still_decides_removal() -> None:
    script = _gate_script()
    removal = script.index('-X DELETE "${api}/issues/${PR}/labels/safety-reviewed"')
    assert '"$previous" != "$DIGEST"' in script[:removal]
