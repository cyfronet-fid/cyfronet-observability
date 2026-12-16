# pylint: disable=missing-module-docstring,missing-function-docstring
from cyfronet_observability import (
    ProcessTraces,
    RequestContext,
    SentryTraceTag,
)


class TestSentryTraceTag:
    """The tag that connects a Sentry event to a trace."""

    def test_event_in_a_span_has_the_trace_id(
        self, traces: ProcessTraces
    ) -> None:
        tracer = traces.provider.get_tracer("test")

        with tracer.start_as_current_span("span") as span:
            event = SentryTraceTag()({"tags": {"dh.variant": "dh"}}, {})

        trace_id = format(span.get_span_context().trace_id, "032x")
        assert event["tags"] == {
            "dh.variant": "dh",
            "otel_trace_id": trace_id,
        }

    def test_event_without_tags_gets_the_tag(
        self, traces: ProcessTraces
    ) -> None:
        tracer = traces.provider.get_tracer("test")

        with tracer.start_as_current_span("span"):
            event = SentryTraceTag()({}, {})

        assert list(event["tags"]) == ["otel_trace_id"]

    def test_event_out_of_a_span_stays_as_it_is(self) -> None:
        assert SentryTraceTag()({"message": "failed"}, {}) == {
            "message": "failed"
        }

    def test_event_after_the_span_has_the_trace_id_of_the_request(
        self, traces: ProcessTraces, request_context: RequestContext
    ) -> None:
        tracer = traces.provider.get_tracer("test")

        with tracer.start_as_current_span("span") as span:
            request_context.start("request-1")
        event = SentryTraceTag(request_context)({}, {})

        trace_id = format(span.get_span_context().trace_id, "032x")
        assert event["tags"] == {"otel_trace_id": trace_id}
