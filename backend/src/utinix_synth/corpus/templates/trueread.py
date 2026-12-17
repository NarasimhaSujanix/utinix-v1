"""TrueRead field training FAQ and OCR model release notes, from ``facts`` and ``history``."""

from __future__ import annotations

from datetime import timedelta

from utinix_synth.corpus.model import Document
from utinix_synth.corpus.templates.fmt import day
from utinix_synth.world import facts as f
from utinix_synth.world.config import ORG_NAME, ORG_SHORT
from utinix_synth.world.history import OCR_DIP_MONTH, READING_STATUS_TEXT

FIELD_AUDIENCE = ("meter-reading", "field-staff", "billing")
RELEASE_AUDIENCE = ("it", "meter-reading", "billing", "management")
ROLLOUT = OCR_DIP_MONTH  # v3.2 went to every handheld on this date
_CODE_USE = {
    "OK": "The register was read. Take the photo; the reading is saved with the OCR value.",
    "DL": "The premises or meter box was locked. Photograph the locked door or box.",
    "MD": "The meter is damaged, stuck or burnt. Photograph the meter.",
    "ND": "The meter display is blank or unreadable. Photograph the display.",
    "NR": "The meter could not be visited. Select the reason in the app; no photo is needed.",
}


def _percent(fraction: float) -> str:
    return f"{fraction * 100:.0f}%"


def _faq() -> Document:
    if set(_CODE_USE) != set(READING_STATUS_TEXT):
        raise ValueError("exception codes changed in history.py: update trueread.py")
    rows = ["| Code | Meaning | What to do |", "|---|---|---|"]
    rows += [f"| {c} | {text} | {_CODE_USE[c]} |" for c, text in READING_STATUS_TEXT.items()]
    codes = "\n".join(rows)
    threshold = f.OCR_REVIEW_BELOW_CONFIDENCE
    body = f"""
{ORG_NAME}, Meter Reading. Training FAQ for meter readers and supervisors using the TrueRead
handheld. Current OCR model on the handhelds: {f.OCR_MODEL_FIX}.

## Q1. What does the TrueRead handheld do?

Q1.1 It shows the day's route, records each meter reading with a photograph, reads the register
from the photo by OCR, prints the spot bill, and syncs the readings to billing.

## Q2. How do I take a good meter photo?

Q2.1 Hold the handheld square to the meter, about 20 cm away, so the whole register and the
meter serial number are inside the frame. Wipe the glass if it is dusty or wet.

Q2.2 Avoid glare: tilt the handheld slightly or shade the meter with your hand in bright sun or
when the glass is wet. Use the flash inside dark meter boxes.

Q2.3 Retake the photo if the app shows "blurred" or "register not found". The app keeps only the
last photo.

## Q3. What is OCR and the confidence score?

Q3.1 The OCR model reads the digits of the register from the photo and gives a confidence score
between 0 and 1. The app shows your typed reading and the OCR value side by side.

Q3.2 If your typed reading and the OCR value differ, check the meter again before saving.
Never change a reading to match the OCR value without looking at the meter.

## Q4. When does a reading go for review?

Q4.1 A reading goes to the supervisor's review queue when the OCR confidence is below
{threshold:.2f} ({_percent(threshold)}), or when the typed reading and the OCR value differ.

Q4.2 The supervisor compares the photo with the typed reading and either accepts it, corrects it
with a reason, or sends the meter for a re-read. Readings in review are not billed until they
are cleared.

## Q5. What are the exception codes?

Q5.1 When a meter cannot be read, choose the exception code instead of a reading:

{codes}

Q5.2 A bill for a meter with code DL, MD, ND or NR is raised on average consumption under the
Supply Code, and adjusted on the next actual reading. Use the right code: a wrong "Door locked"
hides a defective meter.

## Q6. What is the QC sample?

Q6.1 Every day {f.QC_SAMPLE_PCT}% of each reader's accepted readings are picked at random for
quality check (QC). A supervisor checks the photo against the reading.

Q6.2 QC results are shown on the reader's monthly scorecard. Repeated mismatches lead to
retraining; a deliberate false reading is a disciplinary matter.

## Q7. How and when do readings sync?

Q7.1 Readings sync automatically whenever the handheld has a mobile signal. Sync at least once
before leaving the route and again at the section office at the end of the day.

Q7.2 If the handheld shows readings waiting to sync for more than two hours with a signal,
restart the app. If they still do not sync, raise an IT service desk ticket with the section
code; do not reset the handheld, because unsynced readings would be lost.

## Q8. What if the handheld is faulty?

Q8.1 Report the fault on the IT service desk. Under the support contract the vendor provides a
standby handheld or a repair within the response time; carry on with a paper reading sheet only
if the supervisor approves.
"""
    return Document(
        key="ops-trueread-field-faq",
        title="TrueRead Handheld Training FAQ for Field Staff (synthetic)",
        collection="Operations",
        audience=FIELD_AUDIENCE,
        effective_from=f.OCR_MODEL_FIX_DATE + timedelta(days=7),
        language="en",
        body=body.strip() + "\n",
        source="templates/trueread.py",
    )


def _release_v32() -> Document:
    body = f"""
{ORG_SHORT} IT, TrueRead. Release notes for the meter OCR model {f.OCR_MODEL_AFTER}, replacing
{f.OCR_MODEL_BEFORE}. Rolled out to all handhelds on {day(ROLLOUT)}.

## 1. What changed

1.1 New digit detector trained on a larger set of meter photographs from all four divisions,
including static meters with LCD displays.

1.2 Faster OCR on the handheld: the result appears in under a second on the current devices.

1.3 The confidence score is now calibrated per digit; the reading's confidence is the lowest digit
confidence.

## 2. Review rule

2.1 Readings with confidence below {f.OCR_REVIEW_BELOW_CONFIDENCE:.2f} go to the supervisor's
review queue. The {f.QC_SAMPLE_PCT}% daily QC sample is unchanged.

## 3. Known issues

3.1 Photos with strong glare or water drops on the meter glass may be read with a wrong digit and
a confidence close to the review threshold. Field staff should shade the meter and wipe the
glass. A fix is under test.

## 4. Rollback

4.1 If accuracy on the QC sample drops noticeably, IT can roll the handhelds back to
{f.OCR_MODEL_BEFORE} from the device management console within a day.
"""
    return Document(
        key="it-ocr-release-v3-2",
        title=f"Release Notes: {f.OCR_MODEL_AFTER} meter OCR model (synthetic)",
        collection="IT",
        audience=RELEASE_AUDIENCE,
        effective_from=ROLLOUT,
        language="en",
        body=body.strip() + "\n",
        source="templates/trueread.py",
    )


def _release_v321() -> Document:
    body = f"""
{ORG_SHORT} IT, TrueRead. Release notes for the meter OCR model {f.OCR_MODEL_FIX}, a fix release
for {f.OCR_MODEL_AFTER}. Rolled out to all handhelds on {day(f.OCR_MODEL_FIX_DATE)}.

## 1. Why this release

1.1 After {f.OCR_MODEL_AFTER} went live on {day(ROLLOUT)}, the QC sample and the review queue
showed more wrong digits in readings taken in July, mostly on photos with monsoon glare and
water drops on the meter glass. The confusions were mostly 6 and 8, 1 and 7, and 3 and 8.

## 2. What changed

2.1 Glare and reflection handling: the model now detects bright reflections and wet glass and
lowers the confidence of the affected digits, so such readings go to review instead of being
accepted.

2.2 Retrained on July photographs with glare, corrected by supervisors in the review queue.

2.3 The app asks the reader to retake the photo when it detects strong glare.

## 3. What did not change

3.1 The review threshold ({f.OCR_REVIEW_BELOW_CONFIDENCE:.2f}) and the {f.QC_SAMPLE_PCT}% QC
sample are unchanged.

## 4. Action for divisions

4.1 Supervisors should re-check readings from July that were accepted without review and look
for unusual consumption, and raise bill revisions where a misread is confirmed.
"""
    return Document(
        key="it-ocr-release-v3-2-1",
        title=f"Release Notes: {f.OCR_MODEL_FIX} meter OCR fix (synthetic)",
        collection="IT",
        audience=RELEASE_AUDIENCE,
        effective_from=f.OCR_MODEL_FIX_DATE,
        language="en",
        body=body.strip() + "\n",
        source="templates/trueread.py",
    )


def trueread_documents() -> list[Document]:
    return [_faq(), _release_v32(), _release_v321()]
