# cyfronet-observability

JSON log entries and OTLP traces for the Cyfronet Python applications. The
field names are the same as in the Marketplace.

- Each log entry is one flat JSON object on one line of the standard output.
- The spans go to an OTLP collector with HTTP.
- Each HTTP request gives one request entry.

The library supports Python 3.10 and later.

## Installation

Each GitHub release of this repository has a wheel. Give the address of the
wheel to the dependency tool of the application:

```
cyfronet-observability[celery,requests] @ <address of the wheel>
```

## Extras

| Extra | Necessary for |
| --- | --- |
| `sqlalchemy` | `cyfronet_observability.query_count` |
| `celery` | `cyfronet_observability.celery_worker` and the spans of the tasks |
| `fastapi` | The request spans of a FastAPI version without built-in tracing |
| `aiohttp`, `httpx`, `requests` | The spans of the HTTP clients |

## Web application

```python
import logging
import os

from fastapi import FastAPI
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from sqlalchemy import create_engine

from cyfronet_observability import (
    JsonLogFormatter,
    ProcessLogs,
    ProcessTraces,
    RequestContext,
    RequestLogMiddleware,
    ServiceResource,
    UvicornLogs,
)
from cyfronet_observability.query_count import QueryCounter

resource = ServiceResource(
    namespace="discovery-hub",
    name="web",
    version=os.getenv("SENTRY_RELEASE"),
    environment=os.getenv("SENTRY_ENVIRONMENT"),
    attributes={"dh.variant": os.getenv("SENTRY_VARIANT")},
)
context = RequestContext()
ProcessLogs(
    JsonLogFormatter(resource.fields, [context]), {"app": "INFO"}
).start()
UvicornLogs().start()

traces = ProcessTraces(
    resource,
    os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"),
    instrumentors=[HTTPXClientInstrumentor()],
)
traces.start()

counter = QueryCounter()
engine = create_engine("sqlite://")
counter.observe(engine)

app = FastAPI()
app.add_middleware(
    RequestLogMiddleware,
    context=context,
    logger=logging.getLogger("app"),
    observers=[counter.start],
)
FastAPIInstrumentor.instrument_app(app, tracer_provider=traces.provider)
app.router.add_event_handler("shutdown", traces.stop)
```

Start Uvicorn with `log_config=None`. If not, Uvicorn adds its text handlers.

Add `RequestLogMiddleware` after the other middlewares of the application. The
time of the request entry then includes their time.

An observer is an asynchronous function. The function gets the ASGI scope and
returns more fields for the request entry, for example `user.id`.

## Celery worker

```python
import os

from opentelemetry.instrumentation.celery import CeleryInstrumentor

from cyfronet_observability import (
    JsonLogFormatter,
    ProcessLogs,
    ProcessTraces,
    ServiceResource,
    TraceContext,
)
from cyfronet_observability.celery_worker import CeleryWorker, TaskContext

resource = ServiceResource(namespace="transform", name="worker")
CeleryWorker(
    ProcessLogs(
        JsonLogFormatter(resource.fields, [TraceContext(), TaskContext()]),
        {"app": "INFO", "celery": "INFO"},
    ),
    ProcessTraces(
        resource,
        os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"),
        instrumentors=[CeleryInstrumentor()],
    ),
).connect()
```

Put the code in the module that makes the Celery application. The pool must be
`prefork` or `solo`.

### Arguments of the tasks

Celery gives its records the attribute `data`, with the arguments of the task.
The library removes this attribute, because an argument can be a secret. The
library does not change the text of a record. Celery writes arguments in the
text in two cases:

- The worker gets a task that is not registered or is not valid.
- The level of the logger `celery.pool` is DEBUG.

## Variables

| Variable | Effect |
| --- | --- |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | The address of the collector, without `/v1/traces`. Without a value, tracing is off. |
| `OTEL_RESOURCE_ATTRIBUTES` | More attributes for the spans. |

The application reads `OTEL_EXPORTER_OTLP_ENDPOINT` and gives the value to
`ProcessTraces`.

## Development

```shell
uv sync --all-extras
uv run pytest
uv run black --check src tests
uv run isort --check src tests
uv run pylint src tests
uv run mypy
```

## Release

1. Merge the changes into `main`. Use Conventional Commits.
2. The workflow `release.yml` opens or updates a release pull request, with
   the new version and the changelog.
3. Merge the release pull request. The workflow makes the GitHub release and
   adds the wheel.

## License

GPL-3.0. Refer to `LICENSE`.
