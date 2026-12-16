"""The log file of a process"""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path


def rotating_file_handler(
    path: Path, *, size: int = 100 * 1024 * 1024, old_files: int = 5
) -> logging.Handler:
    """Rotate a single process's log at `size` bytes and keep `old_files`
    backups. Fall back to stderr if the file cannot be opened."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        return RotatingFileHandler(
            path, maxBytes=size, backupCount=old_files, encoding="utf-8"
        )
    except OSError:
        return logging.StreamHandler()
