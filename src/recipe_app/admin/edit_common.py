"""What every admin write shares: the roles, the refusal, and the audit row."""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import insert, update
from sqlalchemy.ext.asyncio import AsyncConnection

from recipe_app.admin.access import Person, Role
from recipe_app.infra import tables

WRITERS = frozenset({Role.OWNER, Role.PUBLISHER, Role.REVIEWER, Role.WRITER})
REVIEWERS = frozenset({Role.OWNER, Role.PUBLISHER, Role.REVIEWER})
PUBLISHERS = frozenset({Role.OWNER, Role.PUBLISHER})
# Who may write drafts and changesets: writers, and the photo token, whose
# drafts may change only `image` (ADR-0028 rule 8; _only_image).
EDITORS = WRITERS | {Role.PHOTOS}


class EditError(Exception):
    """A refused write: the HTTP status, and a reason a person can read."""

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


def now() -> datetime:
    return datetime.now(UTC)


def need(person: Person, roles: frozenset[Role], doing: str) -> None:
    if person.role not in roles:
        raise EditError(403, f"Your role ({person.role}) can't {doing}.")


async def touch(connection: AsyncConnection, changeset: UUID) -> None:
    await connection.execute(
        update(tables.changesets)
        .where(tables.changesets.c.id == changeset)
        .values(updated_at=now())
    )


async def audit(
    connection: AsyncConnection,
    person: Person,
    action: str,
    entity: str,
    entity_id: Any,
    version: int | None,
    detail: Mapping[str, Any] | None = None,
    *,
    before: str | None = None,
    after: str | None = None,
) -> None:
    await connection.execute(
        insert(tables.audit_log).values(
            at=now(),
            actor=person.email,
            action=action,
            entity=entity,
            entity_id=str(entity_id),
            version=version,
            before_sha256=before,
            after_sha256=after,
            detail=dict(detail or {}),
        )
    )
