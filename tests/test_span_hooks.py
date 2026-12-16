# pylint: disable=missing-module-docstring,missing-function-docstring
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from opentelemetry.instrumentation.aiohttp_client import (
    AioHttpClientInstrumentor,
)
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.instrumentor import BaseInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from opentelemetry.trace import INVALID_SPAN, SpanKind

from cyfronet_observability import (
    ProcessTraces,
    ServiceResource,
    remove_url_query,
)
from tests.conftest import (
    app_with_instrumentation,
    get_with_aiohttp,
    get_with_async_httpx,
    get_with_httpx,
    get_with_requests,
)

SECRET = "secret-of-the-user"


class TestRemoveUrlQuery:
    """The hook that removes the query of a URL from a request span."""

    @pytest.mark.parametrize(
        ("name", "value", "expected"),
        [
            ("http.target", f"/callback?code={SECRET}", "/callback"),
            ("http.url", f"http://hub/a?q={SECRET}", "http://hub/a"),
            ("url.full", f"http://hub/a?q={SECRET}#top", "http://hub/a"),
            ("url.full", "http://hub/a", "http://hub/a"),
            ("url.query", f"code={SECRET}", ""),
        ],
    )
    def test_attribute_has_no_query(
        self,
        traces: ProcessTraces,
        exporter: InMemorySpanExporter,
        name: str,
        value: str,
        expected: str,
    ) -> None:
        tracer = traces.provider.get_tracer("test")
        with tracer.start_as_current_span(
            "span", attributes={name: value, "other": "a?b"}
        ) as span:
            remove_url_query(span)
        traces.stop()

        (ended,) = exporter.get_finished_spans()
        assert dict(ended.attributes or {}) == {name: expected, "other": "a?b"}

    def test_span_that_is_not_recorded_gives_no_error(self) -> None:
        remove_url_query(INVALID_SPAN)

    @pytest.mark.parametrize(
        "traced_client", [app_with_instrumentation], indirect=True
    )
    def test_request_span_has_no_query(
        self,
        traced_client: TestClient,
        traces: ProcessTraces,
        exporter: InMemorySpanExporter,
    ) -> None:
        traced_client.get(f"/items/7?code={SECRET}")
        traces.stop()

        spans = exporter.get_finished_spans()
        assert SpanKind.SERVER in {span.kind for span in spans}
        assert not [span for span in spans if SECRET in span.to_json()]

    @pytest.mark.parametrize(
        ("instrumentor", "get"),
        [
            (HTTPXClientInstrumentor(), get_with_httpx),
            (HTTPXClientInstrumentor(), get_with_async_httpx),
            (RequestsInstrumentor(), get_with_requests),
            (AioHttpClientInstrumentor(), get_with_aiohttp),
        ],
        ids=["httpx", "async-httpx", "requests", "aiohttp"],
    )
    def test_client_span_has_no_query(
        self,
        resource: ServiceResource,
        exporter: InMemorySpanExporter,
        server_address: str,
        instrumentor: BaseInstrumentor,
        get: Callable[[str], None],
    ) -> None:
        """The application gives no hook: `ProcessTraces` adds the hook."""
        traces = ProcessTraces(
            resource,
            server_address,
            exporter_of=lambda endpoint: exporter,
            instrumentors=[instrumentor],
        )
        traces.start()
        try:
            get(f"{server_address}/search?q={SECRET}")
        finally:
            instrumentor.uninstrument()
        traces.stop()

        (span,) = exporter.get_finished_spans()
        assert f"{server_address}/search" in span.to_json()
        assert SECRET not in span.to_json()
