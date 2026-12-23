"""Security events. Ids and codes only, never names, emails or amounts."""

from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb


def record(
    connection: Connection,
    organization_id: UUID,
    actor_id: UUID,
    event_type: str,
    *,
    entity: tuple[str, UUID] | None = None,
    details: dict[str, str] | None = None,
) -> None:
    """Call inside the transaction that makes the change, so that neither exists without the other."""
    entity_type, entity_id = entity or (None, None)
    connection.execute(
        """insert into app.audit_events (organization_id, actor_id, event_type, entity_type, entity_id, details)
           values (%s, %s, %s, %s, %s, %s)""",
        [organization_id, actor_id, event_type, entity_type, entity_id, Jsonb(details or {})],
    )
