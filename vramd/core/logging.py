"""Application-wide logging configuration."""

import logging
from logging.handlers import RotatingFileHandler

from vramd.core.config import VRAMdConfig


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
            handler.close()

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
