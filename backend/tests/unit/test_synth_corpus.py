"""The synthetic corpus: valid front-matter, known audiences, numbers equal to the world modules,
no EV or night-time rate anywhere (EX-07), chunks under the limit, answer keys found by scanning.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import cast

import pytest

from utinix_synth.corpus import answer_keys, build_documents
from utinix_synth.corpus.answers import CASES
from utinix_synth.corpus.chunker import CHUNK_LIMIT, chunk_document
from utinix_synth.corpus.model import DOCS_DIR, Document, parse_markdown, validate
from utinix_synth.corpus.publish import audience_groups, content_hash
from utinix_synth.corpus.templates.fmt import day
from utinix_synth.corpus.templates.hr import hindi_note, note_numbers
from utinix_synth.corpus.templates.procurement import qcbs_scores
from utinix_synth.corpus.templates.tariff import (
    ILLUSTRATION_LOADS_KW,
    TARIFF_KEY,
    TARIFF_TITLE,
    order_of_version,
)
from utinix_synth.world import WorldConfig, build_world, facts
from utinix_synth.world.staff import DEPARTMENTS
from utinix_synth.world.tariff import CATEGORIES, ORDER_2025, ORDER_2026, TariffOrder, charges

WORLD = build_world(WorldConfig(consumers=200, staff=40))
DOCS = build_documents(WORLD)
GROUPS = {g for d in DEPARTMENTS for g in d.groups} | {"approvers", "all-staff"}
EV_OR_NIGHT = re.compile(r"\bEVs?\b|(?i:electric vehicle|time[- ]of[- ]day|night)")
RATE = re.compile(r"Rs\.? ?\d|₹|\bpaise\b|\d+(?:\.\d+)? ?(?:%|per unit|/ ?kWh|per kWh)", re.I)
REQUIRED_KEYS = {"title", "collection", "audience", "effective_from", "language"}


def _doc(key: str, version: int = 1) -> Document:
    return next(d for d in DOCS if d.key == key and d.version == version)


def _section(body: str, heading_start: str) -> str:
    """The text of one ``## `` section whose heading starts with ``heading_start``."""
    for part in re.split(r"(?m)^## ", body):
        if part.startswith(heading_start):
            return part
    raise AssertionError(f"no section starting {heading_start!r}")


def _rupees(text: str) -> list[int]:
    """Every 'Rs 1,234.50' in the text, in paise."""
    out: list[int] = []
    for whole, frac in re.findall(r"Rs ([\d,]+)(?:\.(\d{2}))?", text):
        out.append(int(whole.replace(",", "")) * 100 + int(frac or 0))
    return out


def _percents(text: str) -> list[float]:
    return [float(p) for p in re.findall(r"(\d+(?:\.\d+)?)%", text)]


# ------------------------------------------------------------------ the document set


def test_corpus_has_about_forty_documents_in_every_collection() -> None:
    keys = {d.key for d in DOCS}
    assert 35 <= len(keys) <= 50
    assert {d.collection for d in DOCS} >= {
        "HR", "Commercial and Tariff", "Safety", "Operations", "Procurement", "IT", "Regulatory",
    }  # fmt: skip
    assert {d.language for d in DOCS} >= {"en", "hi", "or"}


@pytest.mark.parametrize("path", sorted(DOCS_DIR.glob("*.md")), ids=lambda p: p.name)
def test_markdown_front_matter_is_valid(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    front = text.split("---\n")[1]
    keys = {line.split(":", 1)[0] for line in front.splitlines() if line and line[0] != " "}
    assert keys >= REQUIRED_KEYS
    doc = parse_markdown(text, path.name)
    assert validate(doc) == []
    assert doc.origin == "file"


def test_front_matter_rejects_bad_documents() -> None:
    good = (
        "---\ntitle: A (synthetic)\ncollection: HR\naudience: [hr]\n"
        "effective_from: 2025-01-01\nlanguage: en\n---\n## 1. X\n\nText.\n"
    )
    assert parse_markdown(good, "sample-doc.md").title == "A (synthetic)"
    for bad in (
        good.replace("A (synthetic)", "A"),
        good.replace("[hr]", "[hr, payroll]"),
        good.replace("collection: HR", "collection: Misc"),
        good.replace("language: en", "language: fr"),
        good.replace("effective_from: 2025-01-01", "effective_from: soon"),
        good.replace("language: en", "language: en\nversion: 2"),
        good.replace("language: en", "language: en\ncolour: red"),
        "no front matter",
    ):
        with pytest.raises(ValueError):  # noqa: PT011 - every failure is a ValueError by design
            parse_markdown(bad, "sample-doc.md")


def test_every_title_ends_with_synthetic() -> None:
    assert all(d.title.endswith("(synthetic)") for d in DOCS)


def test_audiences_use_only_known_groups() -> None:
    for doc in DOCS:
        assert doc.audience
        assert set(doc.audience) <= GROUPS, doc.ref


def test_restricted_documents_exist_for_leak_tests() -> None:
    restricted = {d.audience for d in DOCS if "all-staff" not in d.audience}
    assert {("hr",), ("procurement",), ("vigilance",)} <= restricted
    assert sum(1 for d in DOCS if len(d.audience) == 1 and d.audience[0] != "all-staff") >= 3


def test_audiences_are_published_exactly_as_written() -> None:
    for doc in DOCS:
        assert audience_groups(doc) == frozenset(doc.audience), doc.ref
    assert audience_groups(_doc("hr-leave-rules", 2)) == frozenset({"all-staff"})


def test_audience_is_part_of_the_content_hash() -> None:
    doc = _doc("hr-holiday-list-2026")
    chunks = chunk_document(doc)
    other = Document(
        key=doc.key, title=doc.title, collection=doc.collection, audience=("hr",),
        effective_from=doc.effective_from, language=doc.language, body=doc.body,
    )  # fmt: skip
    assert content_hash(doc, chunks) != content_hash(other, chunks)


def test_no_ev_night_or_time_of_day_rate_is_stated() -> None:
    texts = [d.title + "\n" + d.body for d in DOCS]
    texts += [p.read_text(encoding="utf-8") for p in DOCS_DIR.glob("*.md")]
    for text in texts:
        for sentence in re.split(r"(?<=[.!?।|])\s+|\n", text):
            if EV_OR_NIGHT.search(sentence):
                assert not RATE.search(sentence), sentence


def test_ev_clause_is_in_the_current_tariff_order_only() -> None:
    old, new = _doc(TARIFF_KEY, 1), _doc(TARIFF_KEY, 2)
    assert "electric vehicles (EV)" not in old.body
    gp = _section(new.body, "6. General Purpose")
    assert "### 6.5 Public charging stations for electric vehicles (EV)" in gp
    assert "billed under the General Purpose (LT, below 110 kVA) (GP) category" in gp
    assert "No separate time-of-day or night-time rate is notified" in gp
    others = [d for d in DOCS if d.key != TARIFF_KEY]
    assert not any(re.search(r"\bEVs?\b|electric vehicle", d.body) for d in others)


def test_superseded_versions_are_chained() -> None:
    for key in ("reg-c11-billing-complaints", "hr-leave-rules", TARIFF_KEY):
        v1, v2 = _doc(key, 1), _doc(key, 2)
        assert v2.supersedes == f"{key}@1"
        assert v2.effective_from > v1.effective_from
    assert "7 working days" in _doc("reg-c11-billing-complaints", 1).body
    assert "5 working days" in _doc("reg-c11-billing-complaints", 2).body


def test_every_document_takes_effect_before_the_world_clock() -> None:
    assert all(d.effective_from <= WORLD.now.date() for d in DOCS)


# ------------------------------------------------------------------ chunking


def test_every_chunk_is_under_the_limit_and_keeps_its_heading() -> None:
    for doc in DOCS:
        chunks = chunk_document(doc)
        assert chunks
        for chunk in chunks:
            assert len(chunk.content) < CHUNK_LIMIT, doc.ref
            assert chunk.content.startswith(doc.title + "\n")
            assert chunk.heading in chunk.content


def test_long_clauses_and_tables_are_split_without_losing_text() -> None:
    rows = "\n".join(f"| row {i} | {'value ' * 12}|" for i in range(60))
    sentence = "This sentence is part of a very long clause about permits. "
    body = f"## 1. Long\n\n{sentence * 80}\n\n## 2. Table\n\n| A | B |\n|---|---|\n{rows}\n"
    doc = Document(
        key="long-doc", title="Long (synthetic)", collection="Safety", audience=("safety",),
        effective_from=date(2025, 1, 1), language="en", body=body,
    )  # fmt: skip
    chunks = chunk_document(doc)
    assert len(chunks) > 4
    assert all(len(c.content) < CHUNK_LIMIT for c in chunks)
    table_parts = [c for c in chunks if c.clause_key == "2"]
    assert all("| A | B |\n|---|---|" in c.content for c in table_parts)
    joined = " ".join(c.content for c in chunks)
    assert joined.count("permits") == 80
    assert all(f"| row {i} |" in joined for i in range(60))


def test_hard_wrapped_prose_is_joined_into_one_line() -> None:
    chunk = next(c for c in chunk_document(_doc("supply-code")) if c.clause_key == "2.3")
    days = facts.NEW_CONNECTION_DAYS_NO_EXTENSION
    assert f"shall be released within {days} days of the receipt of a complete" in chunk.content


# ------------------------------------------------------------------ numbers equal the world


def _tariff_doc(order: TariffOrder) -> Document:
    """The tariff orders are versions of one document, in the order of ``ORDERS``."""
    doc = next(d for d in DOCS if d.key == TARIFF_KEY and order_of_version(d.version) is order)
    assert doc.title == TARIFF_TITLE
    assert doc.effective_from == order.effective_from
    return doc


@pytest.mark.parametrize("order", [ORDER_2025, ORDER_2026], ids=lambda o: o.code)
def test_tariff_category_sections_state_exactly_the_tariff_tables(order: TariffOrder) -> None:
    body = _tariff_doc(order).body
    for code, name in CATEGORIES.items():
        text = _section(body, f"{list(CATEGORIES).index(code) + 4}. {name} [category {code}]")
        rate = order.rates[code]
        slabs = order.rates["DOM"].slabs if code == "KJ" else rate.slabs
        allowed = {s.paise_per_kwh for s in slabs} | {rate.fixed_paise_per_kw}
        allowed |= {rate.kj_monthly_paise} - {0}
        allowed |= {rate.fixed_paise_per_kw * kw for kw in ILLUSTRATION_LOADS_KW}
        stated = _rupees(text)
        assert set(stated) <= allowed, code
        assert {s.paise_per_kwh for s in slabs} <= set(stated), code
        if code == "KJ":
            assert rate.kj_monthly_paise in stated
        else:
            assert rate.fixed_paise_per_kw in stated
        assert set(_percents(text)) <= {float(rate.duty_pct)}, code
        if rate.duty_pct:
            assert float(rate.duty_pct) in _percents(text)


@pytest.mark.parametrize("order", [ORDER_2025, ORDER_2026], ids=lambda o: o.code)
def test_tariff_billing_terms_and_meter_rent_match(order: TariffOrder) -> None:
    body = _tariff_doc(order).body
    billing = _section(body, "13. Billing")
    assert f"within {order.due_days} days" in billing
    assert set(_percents(billing)) == {float(order.prompt_rebate_pct), order.dps_pct_per_month}
    rent = _section(body, "12. Meter rent")
    assert set(_rupees(rent)) == {p for p in order.meter_rent_paise.values() if p}
    example = _section(body, "14. Worked example")
    c = charges(order, "DOM", 250, 6.0, "static")
    assert {c.energy, c.fixed, c.duty, c.meter_rent, c.total} <= set(_rupees(example))


def test_changes_section_lists_each_changed_value_from_both_orders() -> None:
    changes = _section(_tariff_doc(ORDER_2026).body, "15. Changes from the 2025-26 order")
    rows = [r for r in changes.splitlines() if r.startswith("| ") and "Category" not in r]
    assert rows
    for row in rows:
        old, new = _rupees(row)
        assert old != new
    dom_old, dom_new = ORDER_2025.rates["DOM"], ORDER_2026.rates["DOM"]
    fixed_row = next(r for r in rows if r.startswith("| Domestic (LT-D) | Fixed"))
    assert _rupees(fixed_row) == [dom_old.fixed_paise_per_kw, dom_new.fixed_paise_per_kw]
    assert "Irrigation Pumping and Agriculture" in changes.split("no change in any charge")[1]


def test_supply_code_states_the_facts() -> None:
    body = _doc("supply-code").body.replace("\n", " ")
    for expected in (
        f"within {facts.NEW_CONNECTION_DAYS_NO_EXTENSION} days",
        f"within {facts.NEW_CONNECTION_DAYS_WITH_EXTENSION} days",
        f"({facts.SECURITY_DEPOSIT_MONTHS}) months of the average expected bill",
        f"notice of {facts.DISCONNECTION_NOTICE_DAYS} clear days",
        f"({facts.DISCONNECTION_ARREARS_MONTHS}) months of current charges",
        f"({facts.THEFT_ASSESSMENT_MULTIPLE}) times the assessed energy charge",
        f"limited to {facts.THEFT_ASSESSMENT_MAX_MONTHS} months",
        f"{facts.THEFT_OBJECTION_DAYS} days to file objections",
    ):
        assert expected in body


def test_leave_rules_and_hindi_translation_state_the_leave_facts() -> None:
    rules = _doc("hr-leave-rules", 2).body
    table = _section(rules, "13. Comparison of leave types")
    for lt in facts.LEAVE_TYPES:
        row = next(r for r in table.splitlines() if r.startswith(f"| {lt.name} ({lt.code})"))
        cells = [c.strip() for c in row.split("|")]
        assert cells[2:4] == ["Yes" if lt.regular else "No", "Yes" if lt.contract else "No"]
        days = lt.per_event_days or lt.days_per_year
        if days:
            assert f"{days} days" in row
        if lt.max_accumulation:
            assert f"{lt.max_accumulation} days" in row
    hindi = _doc("hr-leave-rules-hi").body
    for lt in facts.LEAVE_TYPES:
        note = hindi_note(lt)
        assert note in hindi
        assert sorted(re.findall(r"\d+(?:\.\d+)?", note)) == sorted(note_numbers(lt.note))
    v1 = _section(_doc("hr-leave-rules", 1).body, "9. Maternity Leave")
    assert "Contract staff are not entitled to maternity leave" in v1


def test_circular_c17_states_contract_maternity_leave() -> None:
    ml = next(lt for lt in facts.LEAVE_TYPES if lt.code == "ML")
    body = _doc("hr-circular-c17-2025").body.replace("\n", " ")
    assert f"maternity leave of {ml.per_event_days} days" in body
    assert "with full pay" in body
    assert f"worked for {note_numbers(ml.note)[2]} days" in body


def test_procurement_documents_state_the_facts() -> None:
    assert qcbs_scores()[0].bid.vendor == facts.AWARDED_VENDOR
    comparison = _doc("proc-bid-comparison-handhelds").body
    for bid in facts.BIDS:
        row = next(r for r in comparison.splitlines() if f"| {bid.vendor} |" in r)
        assert bid.price_per_unit_paise in _rupees(row)
        assert f"| {bid.technical_score} |" in row
        assert f"{bid.warranty_months} months" in row
    po = _doc("proc-purchase-order-handhelds").body.replace("\n", " ")
    assert facts.PO_NO in po
    assert f"{facts.PO_LD_PCT_PER_WEEK}% of the value of the undelivered quantity" in po
    assert f"limited to {facts.PO_LD_MAX_PCT}%" in po
    assert f"by {day(facts.PO_DELIVERY_DUE)}" in po
    sla = _doc("proc-sla-handhelds").body.replace("\n", " ")
    assert f"within {facts.SLA_RESPONSE_HOURS_URBAN} hours" in sla
    assert f"within {facts.SLA_RESPONSE_HOURS_RURAL} hours" in sla
    assert f"at least {facts.SLA_UPTIME_PCT:g}%" in sla
    assert facts.SLA_QUARTERLY_FEE_PAISE in _rupees(sla)


def test_trueread_faq_states_review_threshold_and_qc_sample() -> None:
    faq = _doc("ops-trueread-field-faq").body.replace("\n", " ")
    assert f"below {facts.OCR_REVIEW_BELOW_CONFIDENCE:.2f}" in faq
    assert f"{facts.QC_SAMPLE_PCT}% of each reader's" in faq
    assert facts.OCR_MODEL_FIX in _doc("it-ocr-release-v3-2-1").title


# ------------------------------------------------------------------ answer keys and publishing


def test_answer_keys_point_at_existing_clauses() -> None:
    keys = answer_keys(WORLD)
    assert set(keys) == {c.id for c in CASES}
    titles = {d.title for d in DOCS}
    entries = {case_id: cast("dict[str, object]", raw) for case_id, raw in keys.items()}
    for case_id, key in entries.items():
        assert key["expect"] == ("refused" if case_id == "EX-07" else "answered")
        assert key["title"] in titles
        assert key["clause"]
    assert entries["EX-01"]["document_key"] == "hr-circular-c17-2025"
    for case_id in ("EX-05", "EX-06", "EX-07"):
        assert entries[case_id]["document_key"] == TARIFF_KEY
        assert entries[case_id]["version"] == 2
    assert entries["EX-06"]["heading"] == "15. Changes from the 2025-26 order"
    assert entries["EX-07"]["refusal_type"] == "not_found"
    assert entries["EX-07"]["clause"] == "6.5"
    assert entries["EX-28"]["clause"] == "2.3"


def test_content_hash_is_stable_and_sensitive() -> None:
    doc = _doc("supply-code")
    chunks = chunk_document(doc)
    assert content_hash(doc, chunks) == content_hash(doc, chunk_document(doc))
    assert content_hash(doc, chunks) != content_hash(doc, chunks[:-1])
