"""The log entries of a process"""

import logging
import sys
from collections.abc import Mapping
from functools import cached_property
from typing import Optional, TextIO, Union


class ProcessLogs:
    """Writes the records of the `logging` module to one destination.

    `levels` has the name and the level of each logger of the application.
    The other loggers keep their levels.

    The destination defaults to standard output. Pass `stream` to change it
    or `handler` to use a handler such as `rotating_file_handler(path)`."""

    def __init__(
        self,
        formatter: logging.Formatter,
        levels: Mapping[str, Union[int, str]],
        *,
        stream: Optional[TextIO] = None,
        handler: Optional[logging.Handler] = None,
    ):
        self._formatter = formatter
        self._levels = levels
        self._stream = stream
        self._destination = handler

    def start(self) -> None:
        """Send the records to the destination. A second call does not add a
        second handler."""
        logging.getLogger().addHandler(self._handler)
        for name, level in self._levels.items():
            logging.getLogger(name).setLevel(level)

    def add_filter(self, record_filter: logging.Filter) -> None:
        """Give each record to the filter before the formatter reads the
        record. A second call with the same filter has no effect."""
        self._handler.addFilter(record_filter)

    @cached_property
    def _handler(self) -> logging.Handler:
        handler = self._destination or logging.StreamHandler(
            self._stream or sys.stdout
        )
        handler.setFormatter(self._formatter)
        return handler


class UvicornLogs:
    """The loggers of Uvicorn. Uvicorn gives its loggers text handlers."""

    LOGGER_NAMES = ("uvicorn", "uvicorn.error")
    ACCESS_LOGGER_NAME = "uvicorn.access"

    def start(self) -> None:
        """Send the records of Uvicorn to the root logger, and turn the
        access line off. Call the method after Uvicorn sets its loggers."""
        for name in self.LOGGER_NAMES:
            self._send_to_root(logging.getLogger(name))
        self._turn_off(logging.getLogger(self.ACCESS_LOGGER_NAME))

    @staticmethod
    def _send_to_root(logger: logging.Logger) -> None:
        """Without handlers of its own, the records of the logger go to the
        root handler only."""
        logger.handlers.clear()
        logger.propagate = True

    @staticmethod
    def _turn_off(logger: logging.Logger) -> None:
        """The request entry (web.py) replaces the access line.
        Uvicorn does not write the line if its logger has no handlers."""
        logger.handlers.clear()
        logger.propagate = False
