"""The hooks of the OpenTelemetry instrumentations"""

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import Span

# The attributes that hold a URL, a path with the query, or the query only.
URL_ATTRIBUTES = ("http.url", "http.target", "url.full")
QUERY_ATTRIBUTE = "url.query"


def remove_url_query(span: Span, *_: object) -> None:
    """Remove the query of the URL from a request span. A query can hold a
    secret or the search text of a user. Give the function to an
    instrumentation as `request_hook` or `server_request_hook`."""
    if not isinstance(span, ReadableSpan):
        return  # The sampler dropped the span.
    attributes = span.attributes or {}
    for name in URL_ATTRIBUTES:
        if name in attributes:
            span.set_attribute(name, str(attributes[name]).split("?", 1)[0])
    if QUERY_ATTRIBUTE in attributes:
        span.set_attribute(QUERY_ATTRIBUTE, "")


async def async_remove_url_query(span: Span, *_: object) -> None:
    """The same hook for `httpx.AsyncClient`."""
    remove_url_query(span)


HTTP_CLIENT_HOOKS = {
    "request_hook": remove_url_query,
    "async_request_hook": async_remove_url_query,
}
