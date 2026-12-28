"""Centralised, structured logging. No secrets are ever logged."""
from __future__ import annotations

import json
import logging
import sys
from typing import Any

try:
    import structlog  # type: ignore

    _HAS_STRUCTLOG = True
except Exception:  # pragma: no cover
    _HAS_STRUCTLOG = False

_CONFIGURED = False


def _redact(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: ("***REDACTED***" if any(s in k.lower() for s in ("key", "secret", "token", "password", "auth")) else _redact(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_redact(v) for v in obj]
    return obj


class StructuredLogger:
    """Thin wrapper over stdlib logging that accepts structlog-style keyword fields.

    Call sites use `log.info("event", key=value, ...)`; stdlib loggers reject unexpected
    kwargs, so we fold fields into the message as JSON (redacted) instead. `log_event`
    keeps working unchanged.
    """

    def __init__(self, inner: logging.Logger) -> None:
        self._inner = inner

    def _emit(self, level: int, msg: str, *args: Any, **fields: Any) -> None:
        if fields:
            msg = f"{msg} {json.dumps(_redact(fields), default=str)}"
        self._inner.log(level, msg, *args)

    def info(self, msg: str, *args: Any, **fields: Any) -> None:
        self._emit(logging.INFO, msg, *args, **fields)

    def warning(self, msg: str, *args: Any, **fields: Any) -> None:
        self._emit(logging.WARNING, msg, *args, **fields)

    def error(self, msg: str, *args: Any, **fields: Any) -> None:
        self._emit(logging.ERROR, msg, *args, **fields)

    def debug(self, msg: str, *args: Any, **fields: Any) -> None:
        self._emit(logging.DEBUG, msg, *args, **fields)

    def exception(self, msg: str, *args: Any, **fields: Any) -> None:
        if fields:
            msg = f"{msg} {json.dumps(_redact(fields), default=str)}"
        self._inner.exception(msg, *args)


def get_logger(name: str) -> StructuredLogger:
    global _CONFIGURED
    if not _CONFIGURED:
        handler = logging.StreamHandler(sys.stdout)
        if _HAS_STRUCTLOG:
            logging.basicConfig(handlers=[handler], level=logging.INFO)
        else:
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
            logging.basicConfig(handlers=[handler], level=logging.INFO)
        _CONFIGURED = True
    return StructuredLogger(logging.getLogger(name))


def log_event(logger: logging.Logger, event: str, **fields: Any) -> None:
    safe = _redact(fields)
    if _HAS_STRUCTLOG:
        logger.info(event, **safe)  # type: ignore[attr-defined]
    else:
        logger.info("%s %s", event, json.dumps(safe, default=str))
