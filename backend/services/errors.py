"""Application-level error raised by services; main.py maps it to an HTTP response."""
from __future__ import annotations


class ServiceError(Exception):
    def __init__(self, message: str, status_code: int = 400, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.details = details or {}
