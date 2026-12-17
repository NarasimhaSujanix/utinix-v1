"""The handheld tender, its bid comparison, the purchase order and the AMC/SLA, from ``facts``.

The bid comparison computes QCBS scores from ``facts.BIDS`` and refuses to render if the winner
is not ``facts.AWARDED_VENDOR``, so the documents and the procurement database tell one story.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from utinix_synth.corpus.model import Document
from utinix_synth.corpus.templates.fmt import day, pct, rs
from utinix_synth.world import facts as f
from utinix_synth.world.config import ORG_NAME, ORG_SHORT

COLLECTION = "Procurement"
QCBS_TECHNICAL_WEIGHT = 70  # per cent
QCBS_FINANCIAL_WEIGHT = 100 - QCBS_TECHNICAL_WEIGHT
QCBS_MIN_TECHNICAL = 70  # minimum technical score to be opened financially
TENDER_ISSUED = f.TENDER_OPENED - timedelta(days=28)
COMPARISON_DATE = f.TENDER_OPENED + timedelta(days=21)
BID_SECURITY_PAISE = 2_00_000_00
PROCUREMENT_AUDIENCE = ("procurement", "management")


@dataclass(frozen=True, slots=True)
class Score:
    bid: f.Bid
    financial: float
    combined: float


def qcbs_scores() -> list[Score]:
    """Financial score = lowest price / price x 100; combined = weighted sum. Best first."""
    lowest = min(b.price_per_unit_paise for b in f.BIDS)
    tw = QCBS_TECHNICAL_WEIGHT / 100
    scores = [
        Score(b, fin, round(tw * b.technical_score + (1 - tw) * fin, 2))
        for b in f.BIDS
        for fin in [round(lowest / b.price_per_unit_paise * 100, 2)]
    ]
    scores.sort(key=lambda s: s.combined, reverse=True)
    if scores[0].bid.vendor != f.AWARDED_VENDOR:
        raise ValueError("QCBS winner is not facts.AWARDED_VENDOR")
    return scores


def awarded_bid() -> f.Bid:
    return next(b for b in f.BIDS if b.vendor == f.AWARDED_VENDOR)


def po_value_paise() -> int:
    return awarded_bid().price_per_unit_paise * f.PO_QUANTITY


def _tender() -> Document:
    warranty = min(b.warranty_months for b in f.BIDS)
    body = f"""
{ORG_NAME}, Procurement and Stores. Notice Inviting Tender No. {f.TENDER_NO}, dated
{day(TENDER_ISSUED)}. Two-envelope open tender under Quality and Cost Based Selection (QCBS).

## 1. Scope of supply

1.1 {f.TENDER_TITLE}, with charging cradles, protective cases, the spot-billing and meter-reading
application integrated with TrueRead, and training of meter readers.

1.2 Quantity: {f.PO_QUANTITY} handheld devices, delivered to the four division stores in the
quantities stated in the schedule of requirements.

## 2. Key technical requirements

2.1 Rugged Android handheld with an integrated thermal printer, 4G and Bluetooth, an IP65 or
better enclosure, and a battery that lasts a full reading shift.

2.2 Camera with autofocus and flash able to photograph a meter display in daylight and in a
dark meter box; on-device OCR of the meter register with a confidence score for every reading.

2.3 Warranty of at least {warranty} months from the date of acceptance, with a service
centre in Odisha.

2.4 Bidders state the delivery period in weeks from the purchase order and the OCR accuracy they
claim on the {ORG_SHORT} test set of meter photographs.

## 3. Bid submission and opening

3.1 Bids are submitted on the e-procurement portal in two envelopes: technical and financial.

3.2 Bid security (EMD): {rs(BID_SECURITY_PAISE)}, by bank guarantee or online transfer.

3.3 Technical bids are opened on {day(f.TENDER_OPENED)} at 15:00 in the presence of bidders who
wish to attend.

## 4. Evaluation

4.1 Technical bids are scored out of 100 on device quality, OCR accuracy on the test set,
warranty and service network, delivery period and past supply to distribution utilities.

4.2 Only bids scoring at least {QCBS_MIN_TECHNICAL} technical marks are opened financially.

4.3 Financial score = (lowest evaluated price / bidder's price) x 100.

4.4 Combined score = {QCBS_TECHNICAL_WEIGHT}% of the technical score +
{QCBS_FINANCIAL_WEIGHT}% of the financial score
(QCBS {QCBS_TECHNICAL_WEIGHT}/{QCBS_FINANCIAL_WEIGHT}). The contract is awarded to the bid with
the highest combined score.

## 5. Commercial conditions

5.1 Prices are firm, per device, inclusive of delivery to the division stores; GST is shown
separately.

5.2 The purchase order fixes the delivery date. Late delivery attracts liquidated damages as
stated in the purchase order.

5.3 A comprehensive annual maintenance contract with uptime and response-time commitments is
signed with the successful bidder for the warranty period.
"""
    return Document(
        key="proc-tender-handhelds",
        title=f"Tender Notice {f.TENDER_NO}: Spot-billing handheld devices (synthetic)",
        collection=COLLECTION,
        audience=PROCUREMENT_AUDIENCE,
        effective_from=TENDER_ISSUED,
        language="en",
        body=body.strip() + "\n",
        source="templates/procurement.py",
    )


def _comparison() -> Document:
    scores = qcbs_scores()
    rows = [
        "| Rank | Bidder | Price per device | Total for "
        f"{f.PO_QUANTITY} | Warranty | Delivery | OCR accuracy claimed | Technical score | "
        "Financial score | Combined score |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for rank, s in enumerate(scores, start=1):
        b = s.bid
        rows.append(
            f"| {rank} | {b.vendor} | {rs(b.price_per_unit_paise)} | "
            f"{rs(b.price_per_unit_paise * f.PO_QUANTITY)} | {b.warranty_months} months | "
            f"{b.delivery_weeks} weeks | {pct(b.ocr_accuracy_claim_pct)} | {b.technical_score} | "
            f"{s.financial:.2f} | {s.combined:.2f} |"
        )
    remarks = [f"- {s.bid.vendor}: {s.bid.remarks}" for s in scores]
    lowest = min(f.BIDS, key=lambda b: b.price_per_unit_paise)
    fastest = min(f.BIDS, key=lambda b: b.delivery_weeks)
    win = scores[0]
    body = "\n".join(
        [
            f"{ORG_NAME}, Tender Evaluation Committee. Comparative statement for tender "
            f"{f.TENDER_NO} ({f.TENDER_TITLE}), dated {day(COMPARISON_DATE)}. Restricted: "
            "procurement staff only until the award is published.",
            "",
            "## 1. Bids received",
            "",
            f"1.1 {len(f.BIDS)} bids were received and opened on {day(f.TENDER_OPENED)}. All "
            f"scored at least {QCBS_MIN_TECHNICAL} technical marks and were opened financially.",
            "",
            "## 2. Comparative statement (QCBS)",
            "",
            f"2.1 Scores use QCBS {QCBS_TECHNICAL_WEIGHT}/{QCBS_FINANCIAL_WEIGHT}: "
            f"combined score = {QCBS_TECHNICAL_WEIGHT}% technical + "
            f"{QCBS_FINANCIAL_WEIGHT}% financial; financial score = lowest price / price "
            "x 100.",
            "",
            *rows,
            "",
            "## 3. Committee remarks",
            "",
            *remarks,
            "",
            f"3.1 {lowest.vendor} is the lowest price (L1) but has the shortest warranty. "
            f"{fastest.vendor} offers the fastest delivery ({fastest.delivery_weeks} weeks).",
            "",
            "## 4. Recommendation",
            "",
            f"4.1 The committee recommends award to {win.bid.vendor}, which has the highest "
            f"combined score ({win.combined:.2f}), the highest technical score "
            f"({win.bid.technical_score}) and a {win.bid.warranty_months}-month warranty, at "
            f"{rs(win.bid.price_per_unit_paise)} per device, a total of "
            f"{rs(win.bid.price_per_unit_paise * f.PO_QUANTITY)} for {f.PO_QUANTITY} devices "
            "before GST.",
        ]
    )
    return Document(
        key="proc-bid-comparison-handhelds",
        title=f"Bid Comparison Statement for Tender {f.TENDER_NO} (synthetic)",
        collection=COLLECTION,
        audience=("procurement",),
        effective_from=COMPARISON_DATE,
        language="en",
        body=body + "\n",
        source="templates/procurement.py",
    )


def _purchase_order() -> Document:
    bid = awarded_bid()
    value = po_value_paise()
    weeks = (f.PO_DELIVERY_DUE - f.PO_DATE).days // 7
    max_weeks = round(f.PO_LD_MAX_PCT / f.PO_LD_PCT_PER_WEEK)
    body = f"""
{ORG_NAME}, Procurement and Stores. Purchase Order No. {f.PO_NO}, dated {day(f.PO_DATE)}, on
{f.AWARDED_VENDOR} against tender {f.TENDER_NO}.

## 1. Order

1.1 Item: spot-billing handheld device with OCR camera, as per the technical specification of
tender {f.TENDER_NO} and the vendor's accepted bid.

1.2 Quantity: {f.PO_QUANTITY} devices. Unit price: {rs(bid.price_per_unit_paise)}. Order value:
{rs(value)}, plus GST as applicable.

## 2. Delivery

2.1 The full quantity of {f.PO_QUANTITY} devices shall be delivered to the division stores by
{day(f.PO_DELIVERY_DUE)} (about {weeks} weeks from the date of this order). Time is the essence
of this order.

2.2 Part deliveries are accepted. Each consignment is inspected by the store keeper and the
division IT officer, and a goods receipt note is issued for the accepted quantity.

2.3 If the vendor expects a delay, it shall inform {ORG_SHORT} in writing at once with the reasons
and a revised schedule. An extension of the delivery date is valid only if granted in writing by
the Manager (Procurement).

## 3. Liquidated damages

3.1 If any part of the order is not delivered by the delivery date, the vendor shall pay
liquidated damages of {pct(f.PO_LD_PCT_PER_WEEK)} of the value of the undelivered quantity for
each week or part of a week of delay.

3.2 Liquidated damages are limited to {pct(f.PO_LD_MAX_PCT)} of the value of the undelivered
quantity, which is reached after {max_weeks} weeks of delay. Beyond that, {ORG_SHORT} may cancel
the undelivered quantity and buy it elsewhere at the vendor's risk and cost.

3.3 Liquidated damages are recovered from the vendor's bills or from the performance bank
guarantee.

## 4. Payment

4.1 Ninety per cent of the value of each accepted consignment is paid within 30 days of the goods
receipt note; the balance ten per cent on successful installation and training at all divisions.

## 5. Warranty and support

5.1 Warranty: {bid.warranty_months} months from acceptance. Support during the warranty is
governed by the AMC and service level agreement {f.SLA_CONTRACT_NO}.

## 6. Performance security

6.1 The vendor shall furnish a performance bank guarantee of ten per cent of the order value,
valid for the warranty period plus three months, within 15 days of this order.
"""
    return Document(
        key="proc-purchase-order-handhelds",
        title=f"Purchase Order {f.PO_NO}: Handheld devices, terms and delivery (synthetic)",
        collection=COLLECTION,
        audience=PROCUREMENT_AUDIENCE,
        effective_from=f.PO_DATE,
        language="en",
        body=body.strip() + "\n",
        source="templates/procurement.py",
    )


def _sla() -> Document:
    bid = awarded_bid()
    start = f.PO_DELIVERY_DUE + timedelta(days=1)
    max_hours = round(f.SLA_PENALTY_MAX_PCT / f.SLA_PENALTY_PCT_PER_HOUR)
    body = f"""
{ORG_NAME} and {f.SLA_VENDOR}. Annual Maintenance Contract and Service Level Agreement No.
{f.SLA_CONTRACT_NO} for the spot-billing handheld devices supplied under purchase order
{f.PO_NO}.

## 1. Term and fee

1.1 The contract runs from {day(start)} for the warranty period of {bid.warranty_months} months.

1.2 Fee: {rs(f.SLA_QUARTERLY_FEE_PAISE)} per quarter, paid at the end of each quarter after
deduction of any penalties under clause 4.

## 2. Scope of service

2.1 Repair or replacement of faulty devices, batteries, printers and cradles; updates of the
device software and the OCR model; a help line from 08:00 to 20:00 on all days, including
Sundays and holidays.

2.2 A pool of standby devices equal to five per cent of the installed base is kept at the Cuttack
service centre.

## 3. Service levels

3.1 Uptime: at least {pct(f.SLA_UPTIME_PCT)} of devices in working condition in every month,
measured from the device management console.

3.2 Response time for a reported fault: within {f.SLA_RESPONSE_HOURS_URBAN} hours for devices in
urban sections and within {f.SLA_RESPONSE_HOURS_RURAL} hours for devices in rural sections.
Response means a working standby device in the meter reader's hands or the fault repaired.

3.3 Every fault is logged in the {ORG_SHORT} IT service desk; the ticket times are the record for
measuring response.

## 4. Penalties

4.1 For each hour beyond the response time, the vendor pays a penalty of
{pct(f.SLA_PENALTY_PCT_PER_HOUR)} of the quarterly fee.

4.2 Penalties in a quarter are limited to {pct(f.SLA_PENALTY_MAX_PCT)} of the quarterly fee
({rs(round(f.SLA_QUARTERLY_FEE_PAISE * f.SLA_PENALTY_MAX_PCT / 100))}), which is reached after
{max_hours} hours of total delay in the quarter.

4.3 If uptime falls below {pct(f.SLA_UPTIME_PCT)} in two consecutive months, {ORG_SHORT} may
terminate the contract with 30 days' notice.

## 5. Reviews and reports

5.1 The vendor submits a monthly report of faults, response times, uptime and OCR model updates.

5.2 A quarterly review is chaired by the Manager (IT) with the Manager (Procurement).
"""
    return Document(
        key="proc-sla-handhelds",
        title=f"AMC and Service Level Agreement {f.SLA_CONTRACT_NO}: Handheld devices (synthetic)",
        collection=COLLECTION,
        audience=(*PROCUREMENT_AUDIENCE, "it"),
        effective_from=start - timedelta(days=30),
        language="en",
        body=body.strip() + "\n",
        source="templates/procurement.py",
    )


def procurement_documents() -> list[Document]:
    if not f.TENDER_OPENED < f.PO_DATE < f.PO_DELIVERY_DUE:
        raise ValueError("procurement dates out of order")
    return [_tender(), _comparison(), _purchase_order(), _sla()]
