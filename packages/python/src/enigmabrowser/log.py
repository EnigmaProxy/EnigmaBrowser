"""Logging configuration.

EnigmaBrowser logs through the standard ``logging`` module under the
``enigmabrowser`` logger. Nothing is configured unless the application calls
:func:`configure_logging` or sets ``ENIGMABROWSER_LOG_LEVEL``. Secrets are never
logged: proxy URLs are always rendered with :meth:`ProxyConfig.redacted`.
"""

from __future__ import annotations

import logging
import os
from typing import Optional, Union

LOGGER_NAME = "enigmabrowser"
_LEVELS = {"debug", "info", "warning", "error", "critical"}

logger = logging.getLogger(LOGGER_NAME)
logger.addHandler(logging.NullHandler())


def get_logger(name: Optional[str] = None) -> logging.Logger:
    return logger if not name else logger.getChild(name)


def configure_logging(level: Union[str, int] = "info", *, fmt: Optional[str] = None) -> logging.Logger:
    """Attach a stderr handler to the ``enigmabrowser`` logger."""
    if isinstance(level, str):
        if level.lower() not in _LEVELS:
            raise ValueError(f"invalid log level {level!r}; expected one of {sorted(_LEVELS)}")
        level = getattr(logging, level.upper())
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(fmt or "%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    for existing in list(logger.handlers):
        if isinstance(existing, logging.StreamHandler) and not isinstance(existing, logging.NullHandler):
            logger.removeHandler(existing)
    logger.addHandler(handler)
    logger.setLevel(level)
    return logger


def configure_from_env() -> None:
    level = os.environ.get("ENIGMABROWSER_LOG_LEVEL")
    if level:
        configure_logging(level)
