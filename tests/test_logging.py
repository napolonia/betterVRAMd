"""Tests for application logging configuration."""

import logging

import pytest

from vramd.core.config import VRAMdConfig
from vramd.core.logging import configure_logging


@pytest.mark.parametrize(
    ("debug", "log_level", "expected_level"),
    [
        (True, "INFO", logging.DEBUG),
        (False, "WARNING", logging.WARNING),
    ],
)
def test_configure_logging_respects_debug_and_log_level(
    monkeypatch, debug, log_level, expected_level
):
    # Use an isolated logger so this test does not alter the application's
    # process-wide logger or handlers used by other tests. Preserve the normal
    # root/other logger lookup behavior because pytest calls getLogger() too.
    logger = logging.Logger("test-vramd-logging")
    original_get_logger = logging.getLogger

    def get_logger(name=None):
        if name == "vramd":
            return logger
        if name is None:
            return original_get_logger()
        return original_get_logger(name)

    monkeypatch.setattr(logging, "getLogger", get_logger)
    config = VRAMdConfig(
        debug=debug,
        log_level=log_level,
        logging_enabled=True,
        console_logging=False,
        file_logging=False,
    )

    configured_logger = configure_logging(config)

    assert configured_logger is logger
    assert configured_logger.level == expected_level
