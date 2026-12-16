# pylint: disable=missing-module-docstring,missing-function-docstring
import io
from collections.abc import Callable
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from opentelemetry.trace import SpanKind

from cyfronet_observability import ProcessTraces

ReadEntries = Callable[[], list[dict[str, Any]]]


class TestRequestEntry:
    """The log entry of one HTTP request."""

    def test_request_gives_one_entry(
        self, client: TestClient, read_entries: ReadEntries
    ) -> None:
        client.get("/items/7")

        _, entry = read_entries()
        assert entry["severity_text"] == "INFO"
        assert entry["http.request.method"] == "GET"
        assert entry["url.path"] == "/items/7"
        assert entry["http.response.status_code"] == 200
        assert entry["code.namespace"] == "tests.conftest"
        assert entry["code.function"].endswith("item")
        assert entry["duration_ms"] >= 0
        assert entry["body"] == "GET /items/7 200"

    def test_entry_has_no_query(
        self, client: TestClient, stream: io.StringIO
    ) -> None:
        client.get("/items/7?q=personal")

        assert "/items/7" in stream.getvalue()
        assert "personal" not in stream.getvalue()

    def test_entry_has_the_fields_of_the_observers(
        self, client: TestClient, read_entries: ReadEntries
    ) -> None:
        client.get("/unavailable")

        (entry,) = read_entries()
        assert entry["path_length"] == len("/unavailable")

    def test_handled_error_has_the_status_of_the_response(
        self, client: TestClient, read_entries: ReadEntries
    ) -> None:
        client.get("/unavailable")

        (entry,) = read_entries()
        assert entry["http.response.status_code"] == 503
        assert "exception.type" not in entry

    def test_exception_gives_the_status_500_and_the_exception(
        self, client: TestClient, read_entries: ReadEntries
    ) -> None:
        client.get("/broken")

        (entry,) = read_entries()
        assert entry["http.response.status_code"] == 500
        assert entry["exception.type"] == "ValueError"
        assert entry["exception.message"] == "boom"

    def test_request_without_a_route_has_no_code_fields(
        self, client: TestClient, read_entries: ReadEntries
    ) -> None:
        client.get("/absent")

        (entry,) = read_entries()
        assert entry["http.response.status_code"] == 404
        assert "code.namespace" not in entry
        assert "code.function" not in entry

    def test_entry_is_written_before_the_background_tasks(
        self, client: TestClient, read_entries: ReadEntries
    ) -> None:
        client.get("/background")

        bodies = [entry["body"] for entry in read_entries()]
        assert bodies == ["GET /background 200", "in the background"]


class TestRequestId:
    """The id that connects the entries of one request."""

    def test_entries_of_one_request_have_the_same_new_id(
        self, client: TestClient, read_entries: ReadEntries
    ) -> None:
        client.get("/items/7")
        client.get("/items/8")

        ids = [entry["request_id"] for entry in read_entries()]
        assert ids[0] == ids[1]
        assert ids[2] == ids[3]
        assert ids[0] != ids[2]
        assert UUID(ids[0])

    def test_id_comes_from_the_header(
        self, client: TestClient, read_entries: ReadEntries
    ) -> None:
        client.get("/unavailable", headers={"X-Request-Id": 'abc-1 "<x>"'})

        (entry,) = read_entries()
        assert entry["request_id"] == "abc-1x"

    def test_id_has_a_length_limit(
        self, client: TestClient, read_entries: ReadEntries
    ) -> None:
        client.get("/unavailable", headers={"X-Request-Id": "a" * 300})

        (entry,) = read_entries()
        assert entry["request_id"] == "a" * 255


class TestRequestTrace:
    """The entries of a request and the span of the same request. The two
    tools that make request spans are the instrumentation of OpenTelemetry
    and the telemetry of FastAPI."""

    @pytest.mark.parametrize("path", ["/items/7", "/broken"])
    def test_entries_have_the_trace_of_the_request_span(
        self,
        traced_client: TestClient,
        read_entries: ReadEntries,
        traces: ProcessTraces,
        exporter: InMemorySpanExporter,
        path: str,
    ) -> None:
        traced_client.get(path)
        traces.stop()

        (trace_id,) = {
            format(span.context.trace_id, "032x")
            for span in exporter.get_finished_spans()
        }
        assert {entry.get("trace_id") for entry in read_entries()} == {
            trace_id
        }

    def test_request_entry_has_the_id_of_the_request_span(
        self,
        traced_client: TestClient,
        read_entries: ReadEntries,
        traces: ProcessTraces,
        exporter: InMemorySpanExporter,
    ) -> None:
        traced_client.get("/items/7")
        traces.stop()

        (span_id,) = (
            format(span.context.span_id, "016x")
            for span in exporter.get_finished_spans()
            if span.kind is SpanKind.SERVER
        )
        assert read_entries()[-1]["span_id"] == span_id

    @pytest.mark.parametrize("path", ["/items/7", "/unavailable", "/broken"])
    def test_request_span_has_the_code_fields_of_the_entry(
        self,
        traced_client: TestClient,
        read_entries: ReadEntries,
        traces: ProcessTraces,
        exporter: InMemorySpanExporter,
        path: str,
    ) -> None:
        traced_client.get(path)
        traces.stop()

        attributes = self._request_attributes(exporter)
        (entry,) = (item for item in read_entries() if "url.path" in item)
        for name in ("code.namespace", "code.function"):
            assert attributes[name] == entry[name]

    def test_request_span_has_no_fields_of_the_observers(
        self,
        traced_client: TestClient,
        traces: ProcessTraces,
        exporter: InMemorySpanExporter,
    ) -> None:
        """An observer can give the id of the user. A span must not have a
        reference to a user."""
        traced_client.get("/items/7")
        traces.stop()

        assert "path_length" not in self._request_attributes(exporter)

    @staticmethod
    def _request_attributes(exporter: InMemorySpanExporter) -> dict[str, Any]:
        (span,) = (
            span
            for span in exporter.get_finished_spans()
            if span.kind is SpanKind.SERVER
        )
        return dict(span.attributes or {})
