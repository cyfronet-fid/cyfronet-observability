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

The package without an extra has the logs, the traces and the contexts. Add
only the extras that the application needs. If an extra is missing, the import
of its module gives an error with the name of the extra.

| Extra | Necessary for |
| --- | --- |
| `web` | `cyfronet_observability.web`: the request entries of an ASGI application |
| `sqlalchemy` | `cyfronet_observability.sqlalchemy`: the query count, and the spans of the SQL statements |
| `celery` | `cyfronet_observability.celery`: the logs and the traces of a worker, and the spans of the tasks |
| `fastapi` | The request spans of a FastAPI version without built-in tracing |
| `aiohttp`, `httpx`, `requests` | The spans of the HTTP clients |

## Web application

```python
import logging
import os

import sqlalchemy
from fastapi import FastAPI
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

from cyfronet_observability import (
    JsonLogFormatter,
    ProcessLogs,
    ProcessTraces,
    RequestContext,
    ServiceResource,
    UvicornLogs,
    remove_url_query,
)
from cyfronet_observability.sqlalchemy import QueryCounter
from cyfronet_observability.web import RequestLogMiddleware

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
    instrumentors=[HTTPXClientInstrumentor(), SQLAlchemyInstrumentor()],
)
traces.start()

counter = QueryCounter()
engine = sqlalchemy.create_engine("sqlite://")
counter.observe(engine)

app = FastAPI()
app.add_middleware(
    RequestLogMiddleware,
    context=context,
    logger=logging.getLogger("app"),
    observers=[counter.start],
)
FastAPIInstrumentor.instrument_app(
    app,
    tracer_provider=traces.provider,
    server_request_hook=remove_url_query,
    excluded_urls="auth/callback",
)
app.router.add_event_handler("shutdown", traces.stop)
```

Start Uvicorn with `log_config=None`. If not, Uvicorn adds its text handlers.

Add `RequestLogMiddleware` after the other middlewares of the application. The
time of the request entry then includes their time.

An observer is an asynchronous function. The function gets the ASGI scope and
returns more fields for the request entry, for example `user.id`.

The span of the request gets `code.namespace` and `code.function`, as the
request entry does. The span does not get the fields of the observers.

### SQL spans

Call `sqlalchemy.create_engine()` after `traces.start()`. OpenTelemetry
wraps the function on the module when tracing starts. A direct import such
as `from sqlalchemy import create_engine` before startup keeps the original
function and misses SQL statement spans.

To count queries without tracing SQL statements, omit
`SQLAlchemyInstrumentor()` from `instrumentors` and keep `QueryCounter`.

### Log file

To send logs to a rotating file, replace the `ProcessLogs` call in the
web application example with the following code.

```python
from pathlib import Path

from cyfronet_observability import rotating_file_handler

ProcessLogs(
    JsonLogFormatter(resource.fields, [context]),
    {"app": "INFO"},
    handler=rotating_file_handler(Path("log/production.jsonl")),
).start()
```

The handler rotates the file at 100 MiB and keeps five backups by default.
Set `size` in bytes and `old_files` to adjust these limits. If the file
cannot be opened, logs go to stderr. Only one process can write to the file.

### Sentry

`SentryTraceTag` adds the tag `otel_trace_id` to each Sentry event of a
request. The value is equal to the `trace_id` of the log entries.

```python
from sentry_sdk.scope import add_global_event_processor

add_global_event_processor(SentryTraceTag(context))
```

## Secrets and personal data in the spans

| Data | Protection |
| --- | --- |
| The query of a URL in the span of an HTTP client | `ProcessTraces` gives the hook to the instrumentors `aiohttp`, `httpx` and `requests`. |
| The query of a URL in the span of a request | The application gives `server_request_hook=remove_url_query` to `FastAPIInstrumentor`. |
| The `code` of the OIDC callback | The application gives the path of the callback in `excluded_urls`. The callback then has no request span. |
| The text of an SQL error | A rule of the collector removes the text. |

The built-in tracing of FastAPI has no hooks. Use `FastAPIInstrumentor` and
not the built-in tracing.

The instrumentation of SQLAlchemy has no hooks. The message of an SQL error
can hold the values of a row. Add this processor to the traces pipeline of
the collector:

```yaml
processors:
  transform/sql_errors:
    trace_statements:
      - context: span
        conditions:
          - instrumentation_scope.name == "opentelemetry.instrumentation.sqlalchemy"
        statements:
          - set(span.status.message, "")
```

The library does not change the text of the other exceptions. The text can
hold a URL with its query.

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
from cyfronet_observability.celery import CeleryWorker, TaskContext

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
