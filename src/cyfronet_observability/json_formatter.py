"""The JSON format of the log entries"""

import json
import logging
from collections.abc import Mapping, Sequence
from copy import copy
from datetime import datetime, timezone
from functools import partial
from typing import Any

from pythonjsonlogger.core import RESERVED_ATTRS
from pythonjsonlogger.json import JsonFormatter

from cyfronet_observability.context import LogContext


def exception_fields(exception: BaseException) -> dict[str, str]:
    """The type and the message of the exception. The request entry and the
    exception entry have the same fields."""
    cls = type(exception)
    name = cls.__qualname__
    if cls.__module__ != "builtins":
        name = f"{cls.__module__}.{name}"
    return {"exception.type": name, "exception.message": str(exception)}


class JsonLogFormatter(JsonFormatter):
    """Writes a record as one flat JSON object on one line. The field names
    are the same as in the Marketplace. The `extra` values of the record are
    fields of the entry."""

    SEVERITIES = (
        (logging.CRITICAL, "FATAL", 21),
        (logging.ERROR, "ERROR", 17),
        (logging.WARNING, "WARN", 13),
        (logging.INFO, "INFO", 9),
    )
    # Uvicorn adds its message with the colour codes of a terminal.
    OMITTED_ATTRIBUTES = ("color_message",)

    def __init__(
        self, resource: Mapping[str, str], contexts: Sequence[LogContext] = ()
    ):
        super().__init__(
            rename_fields={
                "message": "body",
                "exc_info": "exception.stacktrace",
            },
            static_fields=dict(resource),
            reserved_attrs=[*RESERVED_ATTRS, *self.OMITTED_ATTRIBUTES],
            json_serializer=partial(json.dumps, separators=(",", ":")),
            json_default=str,
            json_ensure_ascii=False,
        )
        self._contexts = contexts

    def add_fields(
        self,
        log_data: dict[str, Any],
        record: logging.LogRecord,
        message_dict: dict[str, Any],
    ) -> None:
        entry_fields = self._entry_fields(record)
        log_data.update(entry_fields)
        super().add_fields(log_data, record, message_dict)
        # The extra fields of a record must not replace the fields of the
        # entry.
        log_data.update(entry_fields)
        for context in self._contexts:
            log_data.update(context.fields())
        if record.exc_info and record.exc_info[1] is not None:
            log_data.update(exception_fields(record.exc_info[1]))

    def _entry_fields(self, record: logging.LogRecord) -> dict[str, object]:
        """The fields that each entry has."""
        time = datetime.fromtimestamp(record.created, timezone.utc)
        text, number = next(
            (
                (text, number)
                for level, text, number in self.SEVERITIES
                if record.levelno >= level
            ),
            ("DEBUG", 5),
        )
        return {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "severity_text": text,
            "severity_number": number,
            "body": record.getMessage(),
            **self.static_fields,
        }

    def process_log_record(self, log_data: dict[str, Any]) -> dict[str, Any]:
        return {
            key: value for key, value in log_data.items() if value is not None
        }

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(self._prepared(record))
        return line.encode("utf-8", "backslashreplace").decode("utf-8")

    @staticmethod
    def _prepared(record: logging.LogRecord) -> logging.LogRecord:
        """A copy of the record that the base class formats correctly. The
        other handlers get the initial record."""
        record = copy(record)
        # A dictionary logged as the message is still the text of the body.
        if isinstance(record.msg, dict):
            record.msg, record.args = record.getMessage(), ()
        # With `exc_info=True` and no exception, the stack trace is the text
        # `NoneType: None`.
        if record.exc_info and record.exc_info[1] is None:
            record.exc_info = record.exc_text = None
        return record
