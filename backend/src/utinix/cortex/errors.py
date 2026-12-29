"""Typed failures. Callers decide what the user sees; Cortex never swallows an error."""

from __future__ import annotations

from typing import Literal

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


class BudgetExceeded(CortexError):
    """The LiteLLM proxy refused the call: a monthly budget is spent (HTTP 422, type
    ``budget_exceeded``; #578). ``scope`` is ``user`` when the proxy named the caller's own
    budget, else ``department`` (the team or its key)."""

    outcome = "refused"

    def __init__(self, message: str, *, scope: Literal["user", "department"]) -> None:
        super().__init__(message)
        self.scope: Literal["user", "department"] = scope


class InvalidModelOutput(CortexError):
    """The server answered, but not in the shape asked for."""

    outcome = "bad_output"


class CatalogueError(CortexError):
    """The catalogue file is invalid or breaks the memory budget."""
