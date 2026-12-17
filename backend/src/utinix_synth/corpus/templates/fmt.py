"""How generated documents write money, percentages and dates. Tests parse with the same rules."""

from __future__ import annotations

from datetime import date


def inr(rupees: int) -> str:
    """Indian digit grouping: 1850000 -> '18,50,000'."""
    sign, digits = ("-", str(-rupees)) if rupees < 0 else ("", str(rupees))
    if len(digits) <= 3:
        return sign + digits
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return sign + ",".join([*groups, tail])


def rs(paise: int) -> str:
    """'Rs 25', 'Rs 4.80', 'Rs 18,50,000'."""
    rupees, rest = divmod(paise, 100)
    return f"Rs {inr(rupees)}" if rest == 0 else f"Rs {inr(rupees)}.{rest:02d}"


def rate(paise: int) -> str:
    """A per-unit rate, always with paise: 'Rs 3.00'."""
    rupees, rest = divmod(paise, 100)
    return f"Rs {inr(rupees)}.{rest:02d}"


def pct(value: float) -> str:
    """'4%', '1.25%', '0.5%'."""
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return f"{text}%"


def day(d: date) -> str:
    """'1 April 2026'."""
    return f"{d.day} {d:%B %Y}"


def number_words(n: int) -> str:
    words = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
             "ten", "eleven", "twelve")  # fmt: skip
    return words[n] if 0 <= n < len(words) else str(n)
