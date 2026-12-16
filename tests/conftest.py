# pylint: disable=missing-function-docstring
"""The fixtures of the tests"""

import asyncio
import gzip
import inspect
import io
import json
import logging
import os
import signal
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import aiohttp
import billiard
import httpx
import pytest
import requests
from celery import Celery
from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.testclient import TestClient
from opentelemetry.instrumentation.celery import CeleryInstrumentor
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (  # pylint: disable=no-name-in-module
    ExportTraceServiceRequest,
)
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool
from starlette.types import Scope

from cyfronet_observability import (
    JsonLogFormatter,
    ProcessLogs,
    ProcessTraces,
    RequestContext,
    ServiceResource,
    TraceContext,
    UvicornLogs,
    remove_url_query,
)
from cyfronet_observability.celery import CeleryWorker, TaskContext
from cyfronet_observability.sqlalchemy import QueryCounter
from cyfronet_observability.web import RequestLogMiddleware

Entry = dict[str, Any]

COLLECTOR = "http://collector.test:4318"
CHANGED_LOGGER_NAMES = (
    None,
    "app",
    *UvicornLogs.LOGGER_NAMES,
    UvicornLogs.ACCESS_LOGGER_NAME,
)

# ---- Modules ----


def import_without(
    module: str, *packages: str
) -> subprocess.CompletedProcess[str]:
    """Import the module in a new process in which Python cannot import the
    packages."""
    blocked = "".join(f"sys.modules[{name!r}] = None; " for name in packages)
    return subprocess.run(
        [sys.executable, "-c", f"import sys; {blocked}import {module}"],
        capture_output=True,
        check=False,
        text=True,
    )


# ---- Logs and traces ----


@pytest.fixture(name="collector_address")
def fixture_collector_address() -> str:
    return COLLECTOR


@pytest.fixture(name="resource")
def fixture_resource() -> ServiceResource:
    return ServiceResource(
        namespace="discovery-hub",
        name="web",
        environment="dev",
        attributes={"dh.variant": "ess"},
    )


@pytest.fixture(name="request_context")
def fixture_request_context() -> RequestContext:
    return RequestContext()


@pytest.fixture(name="loggers")
def fixture_loggers() -> Iterator[None]:
    """Put the loggers back after the test."""
    loggers = [logging.getLogger(name) for name in CHANGED_LOGGER_NAMES]
    state = [
        (logger, logger.handlers[:], logger.propagate, logger.level)
        for logger in loggers
    ]
    yield
    for logger, handlers, propagate, level in state:
        logger.handlers[:] = handlers
        logger.propagate = propagate
        logger.setLevel(level)


@pytest.fixture(name="stream")
def fixture_stream() -> io.StringIO:
    return io.StringIO()


@pytest.fixture(name="read_entries")
def fixture_read_entries(stream: io.StringIO) -> Callable[[], list[Entry]]:
    """Reads the log entries of the stream, one for each line."""
    return lambda: [
        json.loads(line) for line in stream.getvalue().split("\n")[:-1]
    ]


@pytest.fixture(name="logs")
def fixture_logs(
    loggers: None,  # pylint: disable=unused-argument
    stream: io.StringIO,
    resource: ServiceResource,
    request_context: RequestContext,
) -> ProcessLogs:
    """The logs of an application with the logger `app`, after the start."""
    logs = ProcessLogs(
        JsonLogFormatter(resource.fields, [request_context]),
        {"app": "INFO"},
        stream=stream,
    )
    logs.start()
    UvicornLogs().start()
    return logs


@pytest.fixture(name="exporter")
def fixture_exporter() -> InMemorySpanExporter:
    return InMemorySpanExporter()


@pytest.fixture(name="traces")
def fixture_traces(
    resource: ServiceResource, exporter: InMemorySpanExporter
) -> Iterator[ProcessTraces]:
    """Traces that keep the spans in memory."""
    traces = ProcessTraces(
        resource, COLLECTOR, exporter_of=lambda endpoint: exporter
    )
    yield traces
    traces.stop()


# ---- HTTP requests ----


async def path_length(scope: Scope) -> dict[str, int]:
    """An observer of the request."""
    return {"path_length": len(scope["path"])}


def add_routes(app: FastAPI, context: RequestContext) -> TestClient:
    """Add the middleware and the routes to the application."""
    logger = logging.getLogger("app")
    app.add_middleware(
        RequestLogMiddleware,
        context=context,
        logger=logger,
        observers=[path_length],
    )

    @app.get("/items/{item_id}")
    async def item(item_id: str) -> dict[str, str]:
        logger.info("in the endpoint")
        return {"id": item_id}

    @app.get("/unavailable")
    async def unavailable() -> None:
        raise HTTPException(status_code=503)

    @app.get("/broken")
    async def broken() -> None:
        raise ValueError("boom")

    @app.get("/background")
    async def background(tasks: BackgroundTasks) -> None:
        tasks.add_task(logger.info, "in the background")

    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture(name="client")
def fixture_client(
    logs: ProcessLogs,  # pylint: disable=unused-argument
    request_context: RequestContext,
) -> TestClient:
    """A client of an application without traces."""
    return add_routes(FastAPI(), request_context)


def app_with_instrumentation(traces: ProcessTraces) -> FastAPI:
    """Request spans from OpenTelemetry, for each version of FastAPI."""
    app = FastAPI()
    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=traces.provider,
        server_request_hook=remove_url_query,
    )
    return app


def app_with_telemetry(traces: ProcessTraces) -> FastAPI:
    """Request spans from FastAPI. An old version cannot make the spans."""
    if "telemetry" not in inspect.signature(FastAPI).parameters:
        pytest.skip("This version of FastAPI has no telemetry")
    options: dict[str, Any] = {
        "telemetry": {
            "tracer_provider": traces.provider,
            "auto_configure": False,
            "metrics": False,
            "logs": False,
        }
    }
    return FastAPI(**options)


@pytest.fixture(
    name="traced_client",
    params=[app_with_instrumentation, app_with_telemetry],
)
def fixture_traced_client(
    request: pytest.FixtureRequest,
    logs: ProcessLogs,  # pylint: disable=unused-argument
    traces: ProcessTraces,
    request_context: RequestContext,
) -> TestClient:
    """A client of an application with traces."""
    return add_routes(request.param(traces), request_context)


def get_with_httpx(url: str) -> None:
    httpx.get(url)


def get_with_async_httpx(url: str) -> None:
    async def get() -> None:
        async with httpx.AsyncClient() as client:
            await client.get(url)

    asyncio.run(get())


def get_with_requests(url: str) -> None:
    requests.get(url, timeout=5)


def get_with_aiohttp(url: str) -> None:
    async def get() -> None:
        async with aiohttp.ClientSession() as session:
            async with session.get(url):
                pass

    asyncio.run(get())


# ---- SQL statements ----


@pytest.fixture(name="counter")
def fixture_counter() -> QueryCounter:
    return QueryCounter()


@pytest.fixture(name="engine")
def fixture_engine(counter: QueryCounter) -> Engine:
    """An engine that the counter observes."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    counter.observe(engine)
    return engine


# ---- Celery worker ----

ROOT = Path(__file__).resolve().parents[1]
WORKER_TIMEOUT = 60
TASK_NAMES = ("work", "fail")
TASK_SECRET = "token-of-the-marketplace"


class Collector(ThreadingHTTPServer):
    """An OTLP collector that keeps the spans in memory."""

    def __init__(self) -> None:
        self.requests: list[ExportTraceServiceRequest] = []
        super().__init__(("127.0.0.1", 0), CollectorHandler)

    @property
    def address(self) -> str:
        """The value for OTEL_EXPORTER_OTLP_ENDPOINT."""
        return f"http://127.0.0.1:{self.server_port}"

    def spans(self) -> dict[str, Any]:
        """The spans by name."""
        return {
            span.name: span
            for request in self.requests
            for resource_spans in request.resource_spans
            for scope_spans in resource_spans.scope_spans
            for span in scope_spans.spans
        }


class CollectorHandler(BaseHTTPRequestHandler):
    """Reads one batch of spans."""

    server: Collector

    def do_POST(self) -> None:  # pylint: disable=invalid-name
        """Keep the batch."""
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        self.server.requests.append(ExportTraceServiceRequest.FromString(body))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *_: object) -> None:
        """Write no access line."""


@pytest.fixture(name="server_address")
def fixture_server_address() -> Iterator[str]:
    """The address of an HTTP server. The server has no GET method, thus the
    status of each response is 501."""
    server = Collector()
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    yield server.address
    server.shutdown()
    thread.join()
    server.server_close()


def run_worker_app() -> None:
    """Send one task of each type, then run a worker with the `prefork`
    pool. The function runs in a process of its own. The id of a task is
    equal to its name."""
    # The default on macOS is `spawn`. The servers have Linux, with `fork`.
    # pylint: disable-next=no-member
    billiard.set_start_method("fork", force=True)
    resource = ServiceResource(namespace="transform", name="worker")
    CeleryWorker(
        ProcessLogs(
            JsonLogFormatter(resource.fields, [TraceContext(), TaskContext()]),
            {"app": "INFO", "celery": "INFO"},
        ),
        ProcessTraces(
            resource,
            os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"],
            instrumentors=[CeleryInstrumentor()],
        ),
    ).connect()

    directory = os.environ["TEST_BROKER_DIRECTORY"]
    app = Celery("app", broker="filesystem://")
    app.conf.broker_transport_options = {
        "data_folder_in": directory,
        "data_folder_out": directory,
        "control_folder": os.path.join(directory, "control"),
    }

    @app.task(name="work")
    def work(config: dict[str, str]) -> None:
        logging.getLogger("app.tasks").info("%d values", len(config))

    @app.task(name="fail")
    def fail(config: dict[str, str]) -> None:
        raise ValueError(f"boom with {len(config)} values")

    for task in (work, fail):
        task.apply_async(
            args=[{"mp_api_token": TASK_SECRET}], task_id=task.name
        )
    app.worker_main(
        ["worker", "--pool=prefork", "--concurrency=1", "--loglevel=info"]
    )


@dataclass
class WorkerRun:
    """The result of a worker that ran one task of each type."""

    output: str
    spans: dict[str, Any]

    @property
    def entries(self) -> list[Entry]:
        """Each line that is a JSON object. The banner of Celery is text."""
        return [
            json.loads(line)
            for line in self.output.splitlines()
            if line.startswith("{")
        ]

    def entries_of(self, task: str) -> list[Entry]:
        """The entries of the task, from the start to the end."""
        return [
            entry
            for entry in self.entries
            if entry.get("messaging.message.id") == task
        ]


def worker_output(environment: dict[str, str]) -> str:
    """Run the worker until each task ends. The result is the output."""
    lines: list[str] = []
    ended = 0
    with subprocess.Popen(
        [
            sys.executable,
            "-c",
            "from tests.conftest import run_worker_app; run_worker_app()",
        ],
        cwd=ROOT,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ) as process:
        assert process.stdout is not None
        timer = threading.Timer(WORKER_TIMEOUT, process.kill)
        timer.start()
        for line in process.stdout:
            lines.append(line)
            if "succeeded in" in line or "raised unexpected" in line:
                ended += 1
                if ended == len(TASK_NAMES):
                    process.send_signal(signal.SIGTERM)
        timer.cancel()
    return "".join(lines)


@pytest.fixture(name="task_secret")
def fixture_task_secret() -> str:
    """An argument of each task."""
    return TASK_SECRET


@pytest.fixture(name="task_name", params=TASK_NAMES)
def fixture_task_name(request: pytest.FixtureRequest) -> str:
    name: str = request.param
    return name


@pytest.fixture(name="worker_run", scope="session")
def fixture_worker_run(
    tmp_path_factory: pytest.TempPathFactory,
) -> WorkerRun:
    """One run of the worker for all the tests."""
    collector = Collector()
    thread = threading.Thread(target=collector.serve_forever)
    thread.start()
    environment = {
        **os.environ,
        "TEST_BROKER_DIRECTORY": str(tmp_path_factory.mktemp("broker")),
        "OTEL_EXPORTER_OTLP_ENDPOINT": collector.address,
        # The delay is longer than the test. Thus the batch goes out only at
        # the stop of the child process.
        "OTEL_BSP_SCHEDULE_DELAY": str(2 * WORKER_TIMEOUT * 1000),
        # Python cannot read the proxy settings of macOS after a fork.
        "NO_PROXY": "127.0.0.1",
    }
    try:
        output = worker_output(environment)
    finally:
        collector.shutdown()
        thread.join()
        collector.server_close()
    return WorkerRun(output, collector.spans())
