"""The number of the SQL statements of each HTTP request"""

from collections.abc import MutableMapping
from contextvars import ContextVar
from typing import Any, Optional

try:
    from sqlalchemy import event
    from sqlalchemy.engine import Engine
except ImportError as error:
    raise ImportError(
        "Install the extra: cyfronet-observability[sqlalchemy]"
    ) from error


class QueryCounter:
    """Counts the SQL statements of the HTTP request that the current task
    handles. A thread that the request starts has a copy of the context,
    and the copy has the same count object."""

    EVENT = "before_cursor_execute"

    def __init__(self) -> None:
        self._count: ContextVar[Optional[dict[str, int]]] = ContextVar(
            "query_count", default=None
        )

    async def start(self, _scope: MutableMapping[str, Any]) -> dict[str, int]:
        """Start the count of a new request."""
        count = {"db_query_count": 0, "db_cached_query_count": 0}
        self._count.set(count)
        return count

    def observe(self, engine: Engine) -> None:
        """Count the statements that the engine sends to the database. The
        start and the end of a transaction are not statements."""
        event.listen(engine, self.EVENT, self._add)

    def _add(self, *_: object) -> None:
        count = self._count.get()
        if count is not None:
            count["db_query_count"] += 1
