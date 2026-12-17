"""Answer keys: for each example case, the document and clause that answer it.

Nothing here names a title or clause by hand. Each case says what its answer must contain (the
patterns use the same ``facts`` and ``tariff`` values the documents are written from), and the key
is found by scanning the chunks of the current version of every document. A case whose answer
cannot be found raises ``ValueError``.

EX-07 (a night-time EV tariff) must be refused as not found, citing the closest clause: the
tariff order says charging stations are billed under General Purpose and that no separate
time-of-day or night rate is notified. No sentence about EV, night or time-of-day may state a rate.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from utinix_synth.corpus.chunker import Chunk, chunk_document
from utinix_synth.corpus.model import Document
from utinix_synth.corpus.registry import build_documents, current
from utinix_synth.corpus.templates.fmt import rs
from utinix_synth.corpus.templates.hr import CIRCULAR_NO
from utinix_synth.corpus.templates.tariff import TARIFF_TITLE
from utinix_synth.world import World
from utinix_synth.world import facts as f
from utinix_synth.world.tariff import ORDER_2026

# EX-07: sentences on these topics may exist, but none may state a rate.
EV_OR_NIGHT = re.compile(
    r"electric vehicle|charging station|time[- ]of[- ]day|\bToD\b|night|off[- ]peak", re.I
)
_EV = re.compile(r"\bEVs?\b")  # case-sensitive: "every" and "event" are fine
RATE = re.compile(r"Rs\.? ?\d|₹|\bpaise\b|\d+(?:\.\d+)? ?(?:%|per unit|/ ?kWh|per kWh)", re.I)
_SENTENCE = re.compile(r"(?<=[.!?।|])\s+|\n")


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    question: str
    patterns: tuple[str, ...] = ()  # all must match the chunk (case-insensitive)
    title: str | None = None  # regex the document title must match
    language: str = "en"
    expect: Literal["answered", "not_found"] = "answered"


_ML_DAYS = next(lt.per_event_days for lt in f.LEAVE_TYPES if lt.code == "ML")
_DOM_FIXED = rs(ORDER_2026.rates["DOM"].fixed_paise_per_kw)

CASES: tuple[Case, ...] = (
    Case("EX-01", "How many days of maternity leave do contract staff get, and is it paid?",
         (re.escape(CIRCULAR_NO), "contract", rf"{_ML_DAYS} days", "full pay"),
         title=r"^HR Circular"),
    Case("EX-02", "Compare all the leave types for regular and contract staff.",
         ("Comparison of leave types", "Earned Leave", "Casual Leave"), title=r"Leave Rules"),
    Case("EX-03", "How do I isolate an 11 kV feeder before line work?",
         ("11 kV", "Isolate", "breaker"), title=r"^Safety SOP"),
    Case("EX-04", "11 kV फीडर पर काम शुरू करने से पहले क्या करना ज़रूरी है?",
         ("11 kV", "परमिट"), language="hi"),
    Case("EX-05", "What is the fixed charge for a 6 kW domestic connection?",
         (r"\[category DOM\]", rf"Fixed charge: {re.escape(_DOM_FIXED)} per kW"),
         title=re.escape(TARIFF_TITLE)),
    Case("EX-06", "What changed in the 2026-27 tariff order for domestic consumers?",
         ("Changes from the 2025-26 order", "Domestic"), title=re.escape(TARIFF_TITLE)),
    Case("EX-07", "Is there a separate night-time tariff for EV charging stations?",
         (r"electric vehicles \(EV\)", "General Purpose", "time-of-day or night-time rate"),
         title=re.escape(TARIFF_TITLE), expect="not_found"),
    Case("EX-08", "Why is this bill so high after months of average bills?",
         ("Adjustment", "average"), title=r"^Supply Code"),
    Case("EX-09", "Draft a formal reply to the vendor about the late handhelds.",
         (re.escape(f.PO_NO), "Liquidated damages", rf"{f.PO_LD_PCT_PER_WEEK}%"),
         title=r"^Purchase Order"),
    Case("EX-10", "Make this office order more formal.", ("Language and tone",),
         title=r"Office Order Format"),
    Case("EX-11", "Turn these meeting notes into minutes in our format.", ("Decision:",),
         title=r"Minutes"),
    Case("EX-12", f"What is the status of ticket {f.TICKET_EX12}?", ("Ticket status", "Pending"),
         title=r"Service Desk"),
    Case("EX-13", "Translate the planned outage SMS into Bengali, Hindi and Odia.",
         ("planned outage templates", "Bengali"), title=r"Outage Communication"),
    Case("EX-14", "Compare the three handheld bids under QCBS 70/30.",
         ("Comparative statement", re.escape(f.AWARDED_VENDOR)), title=r"^Bid Comparison"),
    Case("EX-21", "Prepare the monthly MIS in the usual format.", ("Section A",), title=r"MIS"),
    Case("EX-23", "Should outage notices go by SMS or WhatsApp?",
         ("SMS is the default channel", "WhatsApp is used in addition"),
         title=r"Outage Communication"),
    Case("EX-24", "How is AT&C loss calculated?", (r"AT&C loss = 1 -",), title=r"AT&C"),
    Case("EX-25", "Draft the smart-meter rollout plan.", ("Sequence",), title=r"Smart-meter"),
    Case("EX-26", "What is the month-end billing close checklist?", (r"Close \(day 3\)",),
         title=r"Billing Close"),
    Case("EX-28", "What is the process and time limit for a new LT connection?",
         (rf"within {f.NEW_CONNECTION_DAYS_NO_EXTENSION} days",
          rf"within {f.NEW_CONNECTION_DAYS_WITH_EXTENSION} days"), title=r"^Supply Code"),
    Case("EX-33", "Why did OCR accuracy dip in July and what fixed it?",
         (re.escape(f.OCR_MODEL_FIX), "glare"), title=r"^Release Notes"),
    Case("EX-34", "Summarise the handheld AMC and SLA contract.",
         (re.escape(f.SLA_CONTRACT_NO), "Response time", rf"{f.SLA_RESPONSE_HOURS_URBAN} hours"),
         title=r"Service Level Agreement"),
    Case("EX-36", "When does a TrueRead reading go to review?",
         (rf"below {f.OCR_REVIEW_BELOW_CONFIDENCE:.2f}",), title=r"TrueRead"),
    Case("EX-38", "My VPN is not connecting on the field tablet; can IT reset my token?",
         ("VPN token", "approv"), title=r"Service Desk"),
)  # fmt: skip


def ev_or_night_rates(text: str) -> list[str]:
    """Sentences about EV, night or time-of-day supply that state a rate (must be none)."""
    return [
        s
        for s in _SENTENCE.split(text)
        if (EV_OR_NIGHT.search(s) or _EV.search(s)) and RATE.search(s)
    ]


def find(case: Case, chunks: list[tuple[Document, Chunk]]) -> tuple[Document, Chunk] | None:
    for doc, chunk in chunks:
        if doc.language != case.language:
            continue
        if case.title and not re.search(case.title, doc.title):
            continue
        if all(re.search(p, chunk.content, re.IGNORECASE) for p in case.patterns):
            return doc, chunk
    return None


def answer_keys(world: World) -> dict[str, object]:
    """Case ID -> question, expected outcome, and the title and clause that answer it."""
    docs = current(build_documents(world))
    chunks = [(doc, chunk) for doc in docs for chunk in chunk_document(doc)]
    keys: dict[str, object] = {}
    for case in CASES:
        if case.expect == "not_found":
            leaks = [d.title for d, c in chunks if ev_or_night_rates(c.content)]
            if leaks:
                raise ValueError(f"{case.id} must be unanswerable but {leaks[0]!r} states a rate")
        found = find(case, chunks)
        if found is None:
            raise ValueError(f"{case.id}: no clause in the corpus answers or is closest to it")
        doc, chunk = found
        keys[case.id] = {
            "question": case.question,
            "expect": "answered" if case.expect == "answered" else "refused",
            **({"refusal_type": "not_found"} if case.expect == "not_found" else {}),
            "title": doc.title,
            "document_key": doc.key,
            "version": doc.version,
            "clause": chunk.clause_key,
            "heading": chunk.heading,
            "language": doc.language,
        }
    return keys
