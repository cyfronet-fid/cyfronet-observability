# pylint: disable=missing-module-docstring,missing-function-docstring
from cyfronet_observability.celery_worker import TaskContext
from tests.conftest import WorkerRun


class TestTaskContext:
    """The fields of the task that runs at this time."""

    def test_context_out_of_a_task_has_no_fields(self) -> None:
        assert not TaskContext().fields()


class TestWorkerLogs:
    """The log entries of a real worker with the `prefork` pool."""

    def test_entry_in_a_task_has_the_fields_of_the_task(
        self, worker_run: WorkerRun, task_name: str
    ) -> None:
        entry = worker_run.entries_of(task_name)[-1]

        assert entry["service.name"] == "worker"
        assert entry["messaging.system"] == "celery"
        assert entry["messaging.destination.name"] == "celery"
        assert entry["celery.task_name"] == task_name

    def test_entry_of_the_application_has_the_fields_of_the_task(
        self, worker_run: WorkerRun
    ) -> None:
        bodies = [entry["body"] for entry in worker_run.entries_of("work")]

        assert "1 values" in bodies

    def test_received_entry_has_the_fields_of_the_task(
        self, worker_run: WorkerRun, task_name: str
    ) -> None:
        """The main process writes the entry, out of the task."""
        entry = worker_run.entries_of(task_name)[0]

        assert "received" in entry["body"]
        assert entry["messaging.system"] == "celery"
        assert entry["celery.task_name"] == task_name

    def test_only_the_last_entry_of_a_task_has_the_time(
        self, worker_run: WorkerRun, task_name: str
    ) -> None:
        *others, last = worker_run.entries_of(task_name)

        assert last["duration_ms"] >= 0
        assert not [entry for entry in others if "duration_ms" in entry]

    def test_failed_task_gives_the_exception_fields(
        self, worker_run: WorkerRun
    ) -> None:
        entry = worker_run.entries_of("fail")[-1]

        assert entry["severity_text"] == "ERROR"
        assert entry["exception.type"] == "ValueError"
        assert entry["exception.message"] == "boom with 1 values"
        assert "ValueError: boom" in entry["exception.stacktrace"]

    def test_output_has_no_arguments_of_a_task(
        self, worker_run: WorkerRun, task_secret: str
    ) -> None:
        """Celery puts the arguments in the attribute `data` of a record."""
        assert worker_run.entries_of("work")
        assert task_secret not in worker_run.output
        assert not [entry for entry in worker_run.entries if "data" in entry]

    def test_each_entry_is_written_one_time(
        self, worker_run: WorkerRun
    ) -> None:
        """Celery sets the logs in the main process and in each child."""
        bodies = [entry["body"] for entry in worker_run.entries_of("work")]

        assert len(bodies) == len(set(bodies)) == 3


class TestWorkerTraces:
    """The spans of a real worker with the `prefork` pool."""

    def test_span_of_a_task_is_sent_when_the_worker_stops(
        self, worker_run: WorkerRun, task_name: str
    ) -> None:
        """The tracer starts after the fork, and the last batch is not
        lost."""
        span = worker_run.spans[f"run/{task_name}"]
        entry = worker_run.entries_of(task_name)[-1]

        assert entry["trace_id"] == span.trace_id.hex()
        assert entry["span_id"] == span.span_id.hex()
