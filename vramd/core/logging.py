"""Application-wide logging configuration and bounded console capture."""

from collections import deque
from datetime import datetime
import logging
import threading
from logging.handlers import RotatingFileHandler

from vramd.core.config import VRAMdConfig


class ConsoleLogBufferHandler(logging.Handler):
    """Keep a bounded, cursor-addressable copy of console log records."""

    def __init__(self, capacity: int = 1000):
        super().__init__()
        self._entries = deque(maxlen=max(1, int(capacity)))
        self._next_id = 0
        self._lock = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            entry = {
                "timestamp": datetime.fromtimestamp(record.created).astimezone().isoformat(timespec="seconds"),
                "level": record.levelname,
                "logger": record.name,
                "message": self.format(record),
            }
            with self._lock:
                self._next_id += 1
                entry["id"] = self._next_id
                self._entries.append(entry)
        except Exception:
            self.handleError(record)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def read_after(self, cursor: int = 0, *, limit: int = 250) -> dict:
        cursor = max(0, int(cursor))
        limit = max(1, min(1000, int(limit)))
        with self._lock:
            cursor = min(cursor, self._next_id)
            entries = list(self._entries)
            oldest_id = entries[0]["id"] if entries else self._next_id + 1
            if cursor == 0:
                selected_source = entries[-limit:]
                dropped = max(0, len(entries) - len(selected_source))
            else:
                dropped = max(0, oldest_id - cursor - 1)
                selected_source = [item for item in entries if item["id"] > cursor][:limit]
            selected = [dict(item) for item in selected_source]
            next_cursor = selected[-1]["id"] if selected else max(cursor, self._next_id if not entries else cursor)
            return {
                "entries": selected,
                "next_cursor": next_cursor,
                "dropped": dropped,
            }


_console_buffer = ConsoleLogBufferHandler()


def get_console_log_buffer() -> ConsoleLogBufferHandler:
    """Return the process-wide bounded console log buffer."""
    return _console_buffer


def configure_logging(config: VRAMdConfig) -> logging.Logger:
    """Configure the vramd logger tree from the existing application settings."""
    logger = logging.getLogger("vramd")
    logger.propagate = False

    level = (
        logging.DEBUG
        if config.debug
        else getattr(logging, str(config.log_level).upper(), logging.INFO)
    )
    if not isinstance(level, int):
        level = logging.INFO
    logger.setLevel(level)

    for handler in tuple(logger.handlers):
        if getattr(handler, "_vramd_managed", False):
            logger.removeHandler(handler)
            if handler is not _console_buffer:
                handler.close()

    _console_buffer.clear()
    _console_buffer.setLevel(level)
    _console_buffer.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    ))

    logger.disabled = not config.logging_enabled
    if not config.logging_enabled:
        if not logger.handlers:
            logger.addHandler(logging.NullHandler())
        return logger

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    if config.console_logging:
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        console._vramd_managed = True
        logger.addHandler(console)
        _console_buffer._vramd_managed = True
        logger.addHandler(_console_buffer)

    if config.file_logging:
        try:
            config.log_directory.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                config.log_directory / "vramd.log",
                maxBytes=config.max_log_file_size_mb * 1024 * 1024,
                backupCount=config.log_backup_count,
                encoding="utf-8",
            )
            file_handler.setFormatter(formatter)
            file_handler._vramd_managed = True
            logger.addHandler(file_handler)
        except OSError:
            # Logging must not prevent model lifecycle or inference startup.
            if not config.console_logging:
                logger.addHandler(logging.NullHandler())

    if not logger.handlers:
        logger.addHandler(logging.NullHandler())

    return logger
