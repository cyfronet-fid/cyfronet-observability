# pylint: disable=missing-module-docstring,missing-function-docstring
import io
import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from cyfronet_observability import (
    JsonLogFormatter,
    ProcessLogs,
    ProcessTraces,
    RequestContext,
    UvicornLogs,
    rotating_file_handler,
)

ReadEntries = Callable[[], list[dict[str, Any]]]


@pytest.mark.usefixtures("logs")
class TestEntry:
    """The format of a log entry."""

    def test_entry_is_one_flat_json_line(self, stream: io.StringIO) -> None:
        logging.getLogger("app").info("hello %s", "hub")

        (line,) = stream.getvalue().splitlines()
        entry = json.loads(line)
        assert entry.pop("timestamp").endswith("Z")
        assert entry == {
            "severity_text": "INFO",
            "severity_number": 9,
            "service.namespace": "discovery-hub",
            "service.name": "web",
            "deployment.environment.name": "dev",
            "dh.variant": "ess",
            "body": "hello hub",
        }

    def test_entry_has_no_spaces_between_the_fields(
        self, stream: io.StringIO
    ) -> None:
        logging.getLogger("app").info("hello")

        line = stream.getvalue()
        assert line.startswith('{"timestamp":"')
        assert '","severity_text":"INFO","severity_number":9,' in line

    @pytest.mark.parametrize(
        ("level", "text", "number"),
        [
            (logging.DEBUG, "DEBUG", 5),
            (logging.INFO, "INFO", 9),
            (logging.WARNING, "WARN", 13),
            (logging.ERROR, "ERROR", 17),
            (logging.CRITICAL, "FATAL", 21),
        ],
    )
    def test_severity_is_the_opentelemetry_severity(
        self, read_entries: ReadEntries, level: int, text: str, number: int
    ) -> None:
        logging.getLogger("app").setLevel(logging.DEBUG)
        logging.getLogger("app").log(level, "hello")

        (entry,) = read_entries()
        assert entry["severity_text"] == text
        assert entry["severity_number"] == number

    def test_text_that_is_not_ascii_stays_as_it_is(
        self, stream: io.StringIO
    ) -> None:
        logging.getLogger("app").info("zażółć")

        assert '"body":"zażółć"' in stream.getvalue()

    def test_character_that_utf8_cannot_write_is_an_escape(
        self, stream: io.StringIO
    ) -> None:
        logging.getLogger("app").info("bad \ud800 end")

        (line,) = stream.getvalue().splitlines()
        line.encode("utf-8")
        assert "bad " in json.loads(line)["body"]

    def test_text_with_more_than_one_line_is_one_entry(
        self, read_entries: ReadEntries
    ) -> None:
        logging.getLogger("app").info("one\ntwo")

        (entry,) = read_entries()
        assert entry["body"] == "one\ntwo"

    def test_dictionary_message_goes_as_text(
        self, read_entries: ReadEntries
    ) -> None:
        logging.getLogger("app").info({"key": object})

        (entry,) = read_entries()
        assert "key" in entry["body"]
        assert "key" not in entry

    def test_message_with_wrong_arguments_goes_without_the_arguments(
        self,
    ) -> None:
        record = logging.makeLogRecord(
            {"msg": "%d items", "args": ("x",), "levelno": logging.INFO}
        )

        entry = json.loads(JsonLogFormatter({}).format(record))
        assert entry["body"] == "%d items"


@pytest.mark.usefixtures("logs")
class TestExtraFields:
    """The `extra` values of a record."""

    def test_record_can_supply_fields(self, read_entries: ReadEntries) -> None:
        logging.getLogger("app").info(
            "hello", extra={"a.b": 1, "missing": None}
        )

        (entry,) = read_entries()
        assert entry["a.b"] == 1
        assert "missing" not in entry
        assert entry["body"] == "hello"

    def test_value_that_json_cannot_write_goes_as_text(
        self, read_entries: ReadEntries
    ) -> None:
        logging.getLogger("app").info("hello", extra={"value": {1}})

        (entry,) = read_entries()
        assert entry["value"] == "{1}"

    def test_record_cannot_replace_the_fields_of_the_entry(
        self, read_entries: ReadEntries
    ) -> None:
        names = (
            "timestamp",
            "severity_text",
            "severity_number",
            "body",
            "service.name",
            "deployment.environment.name",
            "dh.variant",
        )
        logging.getLogger("app").info(
            "hello", extra={name: "replaced" for name in names}
        )

        (entry,) = read_entries()
        assert entry["body"] == "hello"
        assert entry["service.name"] == "web"
        assert entry["dh.variant"] == "ess"
        assert "replaced" not in entry.values()


@pytest.mark.usefixtures("logs")
class TestExceptionEntry:
    """The entry of an exception."""

    def test_exception_goes_to_the_exception_fields(
        self, read_entries: ReadEntries
    ) -> None:
        try:
            raise ValueError("boom")
        except ValueError:
            logging.getLogger("app").exception("failed")

        (entry,) = read_entries()
        assert entry["body"] == "failed"
        assert entry["exception.type"] == "ValueError"
        assert entry["exception.message"] == "boom"
        assert "ValueError: boom" in entry["exception.stacktrace"]

    def test_type_of_an_exception_has_the_module(
        self, read_entries: ReadEntries
    ) -> None:
        try:
            json.loads("{")
        except ValueError:
            logging.getLogger("app").exception("failed")

        (entry,) = read_entries()
        assert entry["exception.type"] == "json.decoder.JSONDecodeError"

    def test_exc_info_without_an_exception_gives_no_exception_fields(
        self, read_entries: ReadEntries
    ) -> None:
        logging.getLogger("app").error("failed", exc_info=True)

        (entry,) = read_entries()
        assert entry["body"] == "failed"
        assert not [name for name in entry if name.startswith("exception.")]


class TestProcessLogs:
    """The levels and the destination of the entries."""

    @pytest.mark.usefixtures("logs")
    def test_entry_below_the_level_is_not_written(
        self, stream: io.StringIO
    ) -> None:
        logging.getLogger("app").debug("hidden")

        assert stream.getvalue() == ""

    def test_second_start_does_not_write_the_entry_two_times(
        self, logs: ProcessLogs, read_entries: ReadEntries
    ) -> None:
        logs.start()
        logging.getLogger("app").info("hello")

        assert len(read_entries()) == 1

    @pytest.mark.usefixtures("loggers")
    def test_default_stream_is_the_standard_output(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        ProcessLogs(JsonLogFormatter({}), {"app": "INFO"}).start()
        logging.getLogger("app").info("hello")

        output = capsys.readouterr()
        assert json.loads(output.out)["body"] == "hello"
        assert output.err == ""


@pytest.mark.usefixtures("loggers")
class TestRotatingFileHandler:
    """The log file in place of the standard output."""

    def test_entries_go_to_the_file_only(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        path = tmp_path / "log" / "production.jsonl"
        self._start(rotating_file_handler(path))

        logging.getLogger("app").info("zażółć")

        (line,) = path.read_text(encoding="utf-8").splitlines()
        assert json.loads(line)["body"] == "zażółć"
        output = capsys.readouterr()
        assert output.out == output.err == ""

    def test_file_at_the_size_limit_becomes_an_old_file(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "app.jsonl"
        self._start(rotating_file_handler(path, size=1, old_files=2))

        for number in range(4):
            logging.getLogger("app").info("entry %d", number)

        bodies = {
            file.name: json.loads(file.read_text(encoding="utf-8"))["body"]
            for file in tmp_path.iterdir()
        }
        assert bodies == {
            "app.jsonl": "entry 3",
            "app.jsonl.1": "entry 2",
            "app.jsonl.2": "entry 1",
        }

    def test_file_that_cannot_open_gives_the_error_output(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        blocked = tmp_path / "log"
        blocked.write_text("not a directory", encoding="utf-8")
        self._start(rotating_file_handler(blocked / "app.jsonl"))

        logging.getLogger("app").info("hello")

        assert json.loads(capsys.readouterr().err)["body"] == "hello"

    @staticmethod
    def _start(handler: logging.Handler) -> None:
        ProcessLogs(
            JsonLogFormatter({}), {"app": "INFO"}, handler=handler
        ).start()


@pytest.mark.usefixtures("logs")
class TestUvicornLogs:
    """The records of Uvicorn."""

    def test_records_go_to_the_same_stream(
        self, read_entries: ReadEntries
    ) -> None:
        logging.getLogger("uvicorn.error").warning("Started")

        (entry,) = read_entries()
        assert entry["body"] == "Started"

    def test_text_handlers_are_removed(
        self, read_entries: ReadEntries
    ) -> None:
        text = io.StringIO()
        for name in ("uvicorn", "uvicorn.access"):
            logging.getLogger(name).addHandler(logging.StreamHandler(text))
        UvicornLogs().start()

        logging.getLogger("uvicorn.error").warning("Started")

        assert text.getvalue() == ""
        assert len(read_entries()) == 1

    def test_access_line_is_off(self) -> None:
        """Uvicorn writes the line only if the logger has handlers."""
        assert not logging.getLogger("uvicorn.access").hasHandlers()

    def test_entry_has_no_colour_message(
        self, read_entries: ReadEntries
    ) -> None:
        logging.getLogger("uvicorn.error").warning(
            "Started %d",
            8,
            extra={"color_message": "Started \x1b[36m%d\x1b[0m"},
        )

        (entry,) = read_entries()
        assert entry["body"] == "Started 8"
        assert "color_message" not in entry


@pytest.mark.usefixtures("logs")
class TestTraceFields:
    """The ids that connect an entry to a trace and to a request."""

    def test_entry_in_a_span_has_the_ids_of_the_trace(
        self, read_entries: ReadEntries, traces: ProcessTraces
    ) -> None:
        tracer = traces.provider.get_tracer("test")

        with tracer.start_as_current_span("span") as span:
            logging.getLogger("app").info("hello")

        (entry,) = read_entries()
        span_context = span.get_span_context()
        assert entry["trace_id"] == format(span_context.trace_id, "032x")
        assert entry["span_id"] == format(span_context.span_id, "016x")
        assert entry["trace_flags"] == "01"

    def test_entry_after_the_span_has_the_ids_of_the_request(
        self,
        read_entries: ReadEntries,
        traces: ProcessTraces,
        request_context: RequestContext,
    ) -> None:
        """The server writes the entry of an exception after the span
        ends."""
        tracer = traces.provider.get_tracer("test")

        with tracer.start_as_current_span("span") as span:
            request_context.start("request-1")
        logging.getLogger("uvicorn.error").error("failed")

        (entry,) = read_entries()
        span_context = span.get_span_context()
        assert entry["request_id"] == "request-1"
        assert entry["trace_id"] == format(span_context.trace_id, "032x")
        assert entry["span_id"] == format(span_context.span_id, "016x")
