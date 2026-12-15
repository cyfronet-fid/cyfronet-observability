"""The fields that identify the process"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cached_property
from typing import Optional

from opentelemetry.sdk.resources import Resource


@dataclass(frozen=True)
class ServiceResource:
    """The fields that stay the same during the life of the process. The log
    entries and the spans have the same fields.

    The application gives its own fields in `attributes`, for example
    `dh.variant`."""

    namespace: str
    name: str
    version: Optional[str] = None
    environment: Optional[str] = None
    attributes: Mapping[str, Optional[str]] = field(default_factory=dict)

    @cached_property
    def fields(self) -> dict[str, str]:
        """The names and the values of the fields. A field without a value
        is not in the dictionary."""
        fields = {
            "service.namespace": self.namespace,
            "service.name": self.name,
            "service.version": self.version,
            "deployment.environment.name": self.environment,
            **self.attributes,
        }
        return {name: value for name, value in fields.items() if value}

    @cached_property
    def span_resource(self) -> Resource:
        """The resource of the spans. The variable
        OTEL_RESOURCE_ATTRIBUTES adds more attributes."""
        return Resource.create(self.fields)
