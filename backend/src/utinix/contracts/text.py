"""`MaskedText`: user text that has passed Shield's ingress masking (I-6).

Hand-written, unlike `contracts/generated/`: it is a type marker, not a wire schema. It lives
here because Shield produces it and Vault and Weave consume it, and those layers may not import
each other.

Only `shield.mask()` constructs it. Repositories accept `MaskedText`, never `str`, so storing
unmasked text is a type error (plan 03 §4.6). Its `repr` hides the text, so a stray log line or
traceback cannot leak it (I-1).

Owner: Weave (Madhan) for `contracts/`; producer Shield (Kartick); consumer Vault (Indra).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True, repr=False)
class MaskedText:
    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str):  # pyright: ignore[reportUnnecessaryIsInstance] - runtime guard for untyped callers
            raise TypeError("MaskedText wraps a str")

    def __repr__(self) -> str:
        return f"MaskedText(<{len(self.value)} chars>)"

    def __len__(self) -> int:
        return len(self.value)
