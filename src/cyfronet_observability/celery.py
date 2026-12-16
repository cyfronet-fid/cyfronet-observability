"""The log entries and the traces of a Celery worker"""

import logging
from time import perf_counter

from cyfronet_observability.logs import ProcessLogs
from cyfronet_observability.traces import ProcessTraces

try:
    from celery import current_task, signals
except ImportError as error:
    raise ImportError(
        "Install the extra: cyfronet-observability[celery]"
    ) from error

SYSTEM = "celery"


class TaskContext:
    """The fields of the Celery task that runs at this time. The names
    follow the OpenTelemetry messaging conventions and the Celery
    instrumentation of OpenTelemetry."""

    def fields(self) -> dict[str, object]:
        """The fields. Out of a task the dictionary is empty."""
        if not current_task:
            return {}
        request = current_task.request
        return {
            "messaging.system": SYSTEM,
            "messaging.message.id": request.id,
            "messaging.destination.name": (request.delivery_info or {}).get(
                "routing_key"
            ),
            "celery.task_name": current_task.name,
        }


class TaskRecordFilter(logging.Filter):
    """Changes the records that Celery writes about a task.

    Celery gives each record the attribute `data`, with the arguments and the
    result of the task. An argument can be a secret. The filter replaces the
    attribute with the id and the name of the task, and with the time of a
    task that ends. The filter drops no record.

    The filter does not change the text of a record. Celery writes arguments
    in the text in two cases:

    - The worker gets a task that is not registered or is not valid.
    - The level of the logger `celery.pool` is DEBUG."""

    LOGGER_PREFIX = "celery."
    END_LOGGER_NAME = "celery.app.trace"

    def __init__(self) -> None:
        super().__init__()
        self._started: dict[str, float] = {}

    def connect(self) -> None:
        """Measure the time of each task."""
        signals.task_prerun.connect(self._start, weak=False)
        signals.task_postrun.connect(self._end, weak=False)

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name.startswith(self.LOGGER_PREFIX):
            data = record.__dict__.pop("data", None)
            if isinstance(data, dict):
                record.__dict__.update(self._fields(record, data))
        return True

    def _fields(
        self, record: logging.LogRecord, data: dict[str, object]
    ) -> dict[str, object]:
        task_id = str(data.get("id"))
        fields: dict[str, object] = {
            "messaging.system": SYSTEM,
            "messaging.message.id": task_id,
            "celery.task_name": data.get("name"),
        }
        started = self._started.get(task_id)
        if record.name == self.END_LOGGER_NAME and started is not None:
            fields["duration_ms"] = round((perf_counter() - started) * 1000, 2)
        return fields

    def _start(self, task_id: str, **_: object) -> None:
        self._started[task_id] = perf_counter()

    def _end(self, task_id: str, **_: object) -> None:
        self._started.pop(task_id, None)


class CeleryWorker:
    """Starts the logs and the traces of a Celery worker at the correct
    time. The pool must be `prefork` or `solo`: Celery does not send the
    signal `worker_process_init` for a different pool."""

    def __init__(self, logs: ProcessLogs, traces: ProcessTraces):
        self._logs = logs
        self._traces = traces
        self._record_filter = TaskRecordFilter()

    def connect(self) -> None:
        """Connect the signals of Celery. Celery sends the signals of the
        worker in a worker only, thus the API can import the module that
        calls this method.

        - The filter replaces the attribute `data` of the records of Celery.
        - With a receiver of `setup_logging`, Celery adds no log handlers.
        - The traces start in each child process: the thread that sends the
          spans does not continue after a fork.
        - The child process stops without the exit handlers of Python, thus
          the last batch of spans needs `worker_process_shutdown`."""
        self._record_filter.connect()
        self._logs.add_filter(self._record_filter)
        signals.setup_logging.connect(self._start_logs, weak=False)
        signals.worker_process_init.connect(self._start_traces, weak=False)
        signals.worker_process_shutdown.connect(self._stop_traces, weak=False)

    def _start_logs(self, **_: object) -> None:
        self._logs.start()

    def _start_traces(self, **_: object) -> None:
        self._traces.start()

    def _stop_traces(self, **_: object) -> None:
        self._traces.stop()
