"""The Sentry tag with the trace id"""

from typing import Any, Optional

from cyfronet_observability.context import LogContext, TraceContext


class SentryTraceTag:
    """A Sentry event processor. The processor adds the OpenTelemetry trace
    id as a tag. Thus a Sentry event leads to the trace and to the log
    entries of the same request. Sentry has a trace id of its own, and the
    name of the tag is different from that id.

    The trace id comes from `context`. Give the `RequestContext` of a web
    application: an event after the end of the span then has the tag too."""

    NAME = "otel_trace_id"

    def __init__(self, context: Optional[LogContext] = None):
        self._context = context or TraceContext()

    def __call__(
        self, event: dict[str, Any], _hint: Optional[dict[str, Any]] = None
    ) -> dict[str, Any]:
        """Add the tag. Without a trace the event does not change."""
        trace_id = self._context.fields().get("trace_id")
        if trace_id:
            event["tags"] = {**(event.get("tags") or {}), self.NAME: trace_id}
        return event
