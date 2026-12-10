"""Starting the after-publish backup on GitHub (ADR-0028 rule 7).

After each publish the publisher starts the `publish-backup.yml` workflow,
which dumps the database to B2 (kept 30 days) and commits the published
files to the private mirror. The token can only start workflows in this one
repository (a fine-grained token with Actions: write), so the job holds no
backup or mirror key itself.
"""

import json
import urllib.request

API = "https://api.github.com/"
REPOSITORY = "nishaj2896/recipe-app"
WORKFLOW = "publish-backup.yml"
TIMEOUT_SECONDS = 10


class DispatchError(Exception):
    """GitHub didn't accept the workflow start."""


def start_backup(token: str, counter: int) -> None:
    """Start the after-publish backup for this publish_log counter."""
    body = json.dumps({"ref": "main", "inputs": {"publish": str(counter)}})
    request = urllib.request.Request(  # noqa: S310 - a fixed https URL
        f"{API}repos/{REPOSITORY}/actions/workflows/{WORKFLOW}/dispatches",
        data=body.encode(),
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as answer:  # noqa: S310
        if answer.status != 204:
            raise DispatchError(f"GitHub answered {answer.status}")
