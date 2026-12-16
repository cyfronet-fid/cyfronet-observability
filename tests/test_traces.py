# pylint: disable=missing-module-docstring,missing-function-docstring
from typing import Optional
from unittest.mock import Mock

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from cyfronet_observability import ProcessTraces, ServiceResource
from cyfronet_observability.span_hooks import HTTP_CLIENT_HOOKS


class TestProcessTraces:
    """The switch, the address and the life of the tracer."""

    @pytest.mark.parametrize(
        "value",
        [
            None,
            "",
            "  ",
            "false",
            "False",
            "FALSE",
            "f",
            "F",
            "0",
            "off",
            "Off",
            "OFF",
        ],
    )
    def test_tracing_is_off_without_a_collector_address(
        self, resource: ServiceResource, value: Optional[str]
    ) -> None:
        instrumentor = Mock()
        traces = ProcessTraces(resource, value, instrumentors=[instrumentor])
        traces.start()

        assert traces.endpoint is None
        assert isinstance(traces.provider, trace.NoOpTracerProvider)
        instrumentor.instrument.assert_not_called()
        traces.stop()

    @pytest.mark.parametrize("end", ["", "/"])
    def test_endpoint_is_the_traces_path_of_the_collector(
        self, resource: ServiceResource, collector_address: str, end: str
    ) -> None:
        traces = ProcessTraces(resource, f"{collector_address}{end}")

        assert traces.endpoint == f"{collector_address}/v1/traces"

    def test_start_gives_the_provider_and_the_hooks_to_the_instrumentors(
        self,
        resource: ServiceResource,
        exporter: InMemorySpanExporter,
        collector_address: str,
    ) -> None:
        instrumentor = Mock()
        traces = ProcessTraces(
            resource,
            collector_address,
            instrumentors=[instrumentor],
            exporter_of=lambda endpoint: exporter,
        )

        traces.start()

        instrumentor.instrument.assert_called_once_with(
            tracer_provider=traces.provider, **HTTP_CLIENT_HOOKS
        )
        traces.stop()

    def test_stop_sends_the_spans_to_the_exporter_of_the_endpoint(
        self,
        resource: ServiceResource,
        exporter: InMemorySpanExporter,
        collector_address: str,
    ) -> None:
        exporter_of = Mock(return_value=exporter)
        traces = ProcessTraces(
            resource, collector_address, exporter_of=exporter_of
        )

        with traces.provider.get_tracer("test").start_as_current_span("span"):
            pass
        traces.stop()

        (span,) = exporter.get_finished_spans()
        exporter_of.assert_called_once_with(f"{collector_address}/v1/traces")
        assert span.name == "span"
        assert resource.fields.items() <= span.resource.attributes.items()
