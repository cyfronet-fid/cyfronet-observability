"""The fields that the current request or the current span gives to a log
entry"""

from collections.abc import Mapping
from contextvars import ContextVar
from typing import Optional, Protocol

from opentelemetry import trace


class LogContext(Protocol):
    """A source of log fields. The formatter reads the fields for each log
    entry. A field with the value None is not in the entry."""

    def fields(self) -> Mapping[str, object]:
        """The fields at the time of the call."""


class TraceContext:
    """The ids of the active span."""

    def fields(self) -> dict[str, object]:
        """The ids. Without an active span the dictionary is empty."""
        return self.fields_of(trace.get_current_span().get_span_context())

    @staticmethod
    def fields_of(span: trace.SpanContext) -> dict[str, object]:
        """The ids of the span. A span that is not valid gives no fields."""
        if not span.is_valid:
            return {}
        return {
            "trace_id": trace.format_trace_id(span.trace_id),
            "span_id": trace.format_span_id(span.span_id),
            "trace_flags": "01" if span.trace_flags.sampled else "00",
        }


class RequestContext:
    """The id and the span of the HTTP request that the current task
    handles. The server runs each request in a task of its own, thus the
    values need no reset. The values stay after the end of the span: an
    entry that the server writes then has the ids of the request too."""

    def __init__(self) -> None:
        self._trace = TraceContext()
        self._request_id: ContextVar[Optional[str]] = ContextVar(
            "request_id", default=None
        )
        self._span_context: ContextVar[trace.SpanContext] = ContextVar(
            "request_span_context", default=trace.INVALID_SPAN_CONTEXT
        )

    def start(self, request_id: str) -> None:
        """Record the id and the active span of a new request."""
        self._request_id.set(request_id)
        self._span_context.set(trace.get_current_span().get_span_context())

    def fields(self) -> dict[str, object]:
        """The id of the request and the ids of the active span. Without an
        active span, the ids of the span at the start of the request."""
        span = self._trace.fields() or self._trace.fields_of(
            self._span_context.get()
        )
        return {"request_id": self._request_id.get(), **span}
