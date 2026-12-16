"""The log entry of each HTTP request. The field names are the same as in
the Marketplace"""

import logging
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from time import perf_counter
from typing import Optional, TypeAlias
from uuid import uuid4

from opentelemetry import trace

from cyfronet_observability.context import RequestContext
from cyfronet_observability.json_formatter import exception_fields

try:
    from starlette.datastructures import Headers
    from starlette.types import ASGIApp, Message, Receive, Scope, Send
except ImportError as error:
    raise ImportError(
        "Install the extra: cyfronet-observability[web]"
    ) from error

# Called at the start of each request. The middleware reads the mapping at
# the end of the request, thus the observer can change the mapping until then.
RequestObserver: TypeAlias = Callable[[Scope], Awaitable[Mapping[str, object]]]

INVALID_REQUEST_ID_CHARS = re.compile(r"[^\w\-@]", re.ASCII)


def request_id(scope: Scope) -> str:
    """Accept up to 255 permitted characters, or generate a request ID."""
    header = Headers(scope=scope).get("x-request-id", "")
    return INVALID_REQUEST_ID_CHARS.sub("", header)[:255] or str(uuid4())


class RequestEntry:
    """The log entry of one HTTP request. The entry has the path without
    the query: a query can hold the search text of a user."""

    EXCEPTION_STATUS = 500

    def __init__(self, scope: Scope):
        self._scope = scope
        self._started = perf_counter()
        self._sources: list[Mapping[str, object]] = []
        self._status: Optional[int] = None
        self._exception: Optional[Exception] = None

    def include(self, source: Mapping[str, object]) -> None:
        """Add the fields of the source to the entry."""
        self._sources.append(source)

    def respond(self, status: int) -> None:
        """Record the status of the response."""
        self._status = status

    def fail(self, exception: Exception) -> None:
        """Record the exception that the application did not handle. The
        server then sends a response with the status 500."""
        self._exception = exception
        self._status = self._status or self.EXCEPTION_STATUS

    def body(self) -> str:
        """The method, the path and the status."""
        parts = (self._scope["method"], self._scope["path"], self._status)
        return " ".join(str(part) for part in parts if part is not None)

    def code_fields(self) -> dict[str, str]:
        """The module and the function of the endpoint. The router adds the
        endpoint to the scope. A request without a route has no endpoint."""
        endpoint = self._scope.get("endpoint")
        fields = {
            "code.namespace": getattr(endpoint, "__module__", None),
            "code.function": getattr(endpoint, "__qualname__", None),
        }
        return {name: value for name, value in fields.items() if value}

    def fields(self) -> dict[str, object]:
        """The fields of the entry. The time ends at the call."""
        fields: dict[str, object] = {
            "http.request.method": self._scope["method"],
            "url.path": self._scope["path"],
            "http.response.status_code": self._status,
            **self.code_fields(),
            "duration_ms": round((perf_counter() - self._started) * 1000, 2),
        }
        for source in self._sources:
            fields.update(source)
        if self._exception is not None:
            fields.update(exception_fields(self._exception))
        return fields


class RequestLogMiddleware:
    """ASGI middleware that writes one log entry for each HTTP request, at
    the end of the response. Put the middleware outside the other
    middlewares: the time of the entry then includes their time.

    The span of the request gets the module and the function of the endpoint
    too. The span does not get the fields of the observers: a span must not
    have a reference to a user."""

    def __init__(
        self,
        app: ASGIApp,
        context: RequestContext,
        logger: logging.Logger,
        observers: Sequence[RequestObserver] = (),
    ):
        self._app = app
        self._context = context
        self._logger = logger
        self._observers = observers

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        self._context.start(request_id(scope))
        span = trace.get_current_span()
        entry = RequestEntry(scope)
        for observer in self._observers:
            entry.include(await observer(scope))
        written = False

        def write() -> None:
            nonlocal written
            if not written:
                written = True
                self._logger.info(entry.body(), extra=entry.fields())

        async def send_and_write(message: Message) -> None:
            if message["type"] == "http.response.start":
                entry.respond(message["status"])
                # The span can end with the response, before the entry.
                span.set_attributes(entry.code_fields())
            await send(message)
            if self._ends_response(message):
                write()

        try:
            await self._app(scope, receive, send_and_write)
        except Exception as exception:
            entry.fail(exception)
            span.set_attributes(entry.code_fields())
            raise
        finally:
            # A failed request and a closed connection have no last message.
            write()

    @staticmethod
    def _ends_response(message: Message) -> bool:
        return message["type"] == "http.response.body" and not message.get(
            "more_body", False
        )
