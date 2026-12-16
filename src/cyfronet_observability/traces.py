"""The traces of a process"""

from collections.abc import Callable, Sequence
from functools import cached_property
from typing import Any, Optional, Protocol

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
    OTLPSpanExporter,
)
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter

from cyfronet_observability.resource import ServiceResource
from cyfronet_observability.span_hooks import HTTP_CLIENT_HOOKS


class Instrumentor(Protocol):
    """An instrumentation of OpenTelemetry, for example
    `HTTPXClientInstrumentor()`."""

    def instrument(self, **kwargs: Any) -> Any:
        """Make spans for the calls of the library."""


class ProcessTraces:
    """Makes the spans of a process and sends the spans to an OTLP
    collector.

    `collector` is the value of OTEL_EXPORTER_OTLP_ENDPOINT. Tracing is off
    without a value, with an empty value, with spaces only and with a value
    that is equal to false, in capital letters or small letters.

    Each instrumentor gets the hooks that remove the query of a URL from the
    spans of an HTTP client."""

    TRACES_PATH = "v1/traces"
    OFF_VALUES = frozenset({"", "false", "f", "0", "off"})

    def __init__(
        self,
        resource: ServiceResource,
        collector: Optional[str],
        *,
        instrumentors: Sequence[Instrumentor] = (),
        exporter_of: Callable[[str], SpanExporter] = OTLPSpanExporter,
    ):
        self._resource = resource
        self._collector = (collector or "").strip()
        self._instrumentors = instrumentors
        self._exporter_of = exporter_of

    @property
    def endpoint(self) -> Optional[str]:
        """The address that gets the spans: the traces path of the
        collector. With tracing off the address is None."""
        if self._collector.lower() in self.OFF_VALUES:
            return None
        return f"{self._collector.rstrip('/')}/{self.TRACES_PATH}"

    @cached_property
    def provider(self) -> trace.TracerProvider:
        """The provider of the spans. With tracing on, the spans go in
        batches to the exporter of the traces address. With tracing off, the
        provider makes no spans, and the log entries have no trace fields.

        The first use starts the thread that sends the batches. A process
        that forks must use the provider after the fork only."""
        if self.endpoint is None:
            return trace.NoOpTracerProvider()

        provider = TracerProvider(resource=self._resource.span_resource)
        provider.add_span_processor(
            BatchSpanProcessor(self._exporter_of(self.endpoint))
        )
        return provider

    def start(self) -> None:
        """With tracing on, start the instrumentors."""
        if self.endpoint is None:
            return

        for instrumentor in self._instrumentors:
            instrumentor.instrument(
                tracer_provider=self.provider, **HTTP_CLIENT_HOOKS
            )

    def stop(self) -> None:
        """Send the last batch. The provider then makes no more spans."""
        if isinstance(self.provider, TracerProvider):
            self.provider.shutdown()
