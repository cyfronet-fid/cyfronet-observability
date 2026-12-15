# pylint: disable=missing-module-docstring,missing-function-docstring
from cyfronet_observability import ServiceResource


class TestServiceResource:
    """The fields that identify the process."""

    def test_fields_have_the_service_and_the_attributes(self) -> None:
        resource = ServiceResource(
            namespace="discovery-hub",
            name="web",
            version="abc123",
            environment="staging",
            attributes={"dh.variant": "dh", "dh.instance": "search.test"},
        )

        assert resource.fields == {
            "service.namespace": "discovery-hub",
            "service.name": "web",
            "service.version": "abc123",
            "deployment.environment.name": "staging",
            "dh.variant": "dh",
            "dh.instance": "search.test",
        }

    def test_field_without_a_value_is_absent(self) -> None:
        resource = ServiceResource(
            namespace="discovery-hub",
            name="web",
            version="",
            attributes={"dh.instance": None},
        )

        assert resource.fields == {
            "service.namespace": "discovery-hub",
            "service.name": "web",
        }

    def test_span_resource_has_the_fields(
        self, resource: ServiceResource
    ) -> None:
        attributes = resource.span_resource.attributes

        assert resource.fields.items() <= attributes.items()

    def test_span_resource_is_made_one_time(
        self, resource: ServiceResource
    ) -> None:
        """`Resource.create` can make a new random `service.instance.id` on
        each call. All the spans must have one resource."""
        span_resource = resource.span_resource

        assert resource.span_resource is span_resource
