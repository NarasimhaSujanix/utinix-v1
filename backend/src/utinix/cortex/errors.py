"""Typed failures. Callers decide what the user sees; Cortex never swallows an error."""

from __future__ import annotations

from utinix.cortex.ports import Outcome


class CortexError(Exception):
    """Base for every model-call failure."""

    outcome: Outcome = "error"


class UnknownAlias(CortexError):
    outcome = "error"


class ModelUnavailable(CortexError):
    """The model server is down, not ready, or unreachable."""

    outcome = "unavailable"


class ModelOverloaded(CortexError):
    """The server shed load (HTTP 429/503). Map to the 'busy, retry in N s' UI state."""

    outcome = "overloaded"

    def __init__(self, message: str, *, retry_after_s: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s


class ModelTimeout(CortexError):
    """No first token, or no completion, within the alias's deadline."""

    outcome = "timeout"


class InvalidModelOutput(CortexError):
    """The server answered, but not in the shape asked for."""

    outcome = "bad_output"


class CatalogueError(CortexError):
    """The catalogue file is invalid or breaks the memory budget."""
