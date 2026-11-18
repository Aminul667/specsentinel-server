"""Logging setup. Every log line carries the current request ID."""

import logging
import logging.config
from contextvars import ContextVar

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_ctx.get()
        return True


def configure_logging(*, debug: bool) -> None:
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "filters": {"request_id": {"()": RequestIdFilter}},
            "formatters": {
                "default": {
                    "format": "%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s",
                }
            },
            "handlers": {
                "console": {
                    "class": "logging.StreamHandler",
                    "formatter": "default",
                    "filters": ["request_id"],
                }
            },
            # Third-party libraries log at INFO+; our own code ("app.*") at DEBUG in development.
            # Keep authlib/httpx quiet: at DEBUG they log OAuth details (e.g. PKCE verifiers).
            "root": {"handlers": ["console"], "level": "INFO"},
            "loggers": {
                "app": {"level": "DEBUG" if debug else "INFO"},
                "sqlalchemy.engine": {"level": "WARNING"},
                "uvicorn.access": {"level": "WARNING"},  # replaced by our access log
                "httpx": {"level": "WARNING"},
                "httpcore": {"level": "WARNING"},
                "authlib": {"level": "WARNING"},
                "aiosmtplib": {"level": "WARNING"},
            },
        }
    )
