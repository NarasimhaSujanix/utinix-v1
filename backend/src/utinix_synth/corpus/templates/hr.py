"""Leave rules (two versions), their Hindi translation and Circular C-17/2025, from ``facts``.

Version 1 of the Leave Rules (April 2024) did not give contract staff maternity leave.
Circular C-17/2025 extended it to them from July 2025, and version 2 of the Rules carries the
amended clause. Every number comes from ``facts.LEAVE_TYPES``; the numbers inside each leave
type's note are copied into the Hindi text positionally, so the translation cannot drift either.
"""

from __future__ import annotations

import re
from datetime import date

from utinix_synth.corpus.model import ALL_STAFF, Document
from utinix_synth.corpus.templates.fmt import day
from utinix_synth.world.config import ORG_NAME, ORG_SHORT
from utinix_synth.world.facts import LEAVE_TYPES, LeaveType

RULES_KEY = "hr-leave-rules"
RULES_TITLE = "HR Leave Rules 2024 (synthetic)"
RULES_V1_FROM = date(2024, 4, 1)
CIRCULAR_NO = "C-17/2025"
CIRCULAR_DATE = date(2025, 6, 20)
CIRCULAR_FROM = date(2025, 7, 1)
CIRCULAR_TITLE = f"HR Circular {CIRCULAR_NO}: Maternity leave for contract staff (synthetic)"
HINDI_TITLE = "एचआर अवकाश नियम 2024 (हिंदी अनुवाद) (synthetic)"
FIRST_TYPE_SECTION = 5

_NUMBER = re.compile(r"\d+(?:\.\d+)?")

# Hindi notes: "{0}", "{1}"... are the numbers of the English note, in order.
_HINDI_NAMES = {
    "EL": "अर्जित अवकाश (Earned Leave)",
    "CL": "आकस्मिक अवकाश (Casual Leave)",
    "HPL": "अर्ध वेतन अवकाश (Half Pay Leave)",
    "SL": "बीमारी अवकाश, संविदा कर्मचारी (Sick Leave)",
    "ML": "मातृत्व अवकाश (Maternity Leave)",
    "PTL": "पितृत्व अवकाश (Paternity Leave)",
    "CO": "प्रतिपूरक अवकाश (Compensatory Off)",
}
_HINDI_NOTES = {
    "EL": "प्रति माह {0} दिन की दर से अर्जित होता है; अधिकतम {1} दिन तक संचित किया जा सकता है।",
    "CL": "{0} दिसंबर को समाप्त हो जाता है; एक बार में {1} दिन से अधिक नहीं।",
    "HPL": "चिकित्सा प्रमाणपत्र पर परिवर्तित किया जा सकता है; एक पूर्ण दिन के लिए दो अर्ध वेतन दिन "
    "घटाए जाते हैं।",
    "SL": "{0} दिन से अधिक होने पर चिकित्सा प्रमाणपत्र आवश्यक है।",
    "ML": "पहले दो बच्चों के लिए {0} सप्ताह, तीसरे बच्चे से {1} सप्ताह। संविदा कर्मचारी पात्र हैं यदि "
    "संभावित प्रसव से पहले के {3} महीनों में उन्होंने {2} दिन कार्य किया हो।",
    "PTL": "बच्चे के जन्म के {0} महीने के भीतर लिया जाना चाहिए।",
    "CO": "उन फील्ड कर्मचारियों के लिए जो बहाली कार्य के दौरान छुट्टी के दिन काम करते हैं; {0} दिन के भीतर "
    "उपयोग करें।",
}


def note_numbers(note: str) -> list[str]:
    """The numbers an English note states, in order (digits only; 'two children' is a count)."""
    return _NUMBER.findall(note)


def hindi_note(lt: LeaveType) -> str:
    numbers = note_numbers(lt.note)
    template = _HINDI_NOTES[lt.code]
    wanted = len(set(re.findall(r"\{(\d+)\}", template)))
    if wanted != len(numbers):
        raise ValueError(f"Hindi note for {lt.code} needs {wanted} numbers, note has {numbers}")
    return template.format(*numbers)


def _ml() -> LeaveType:
    ml = next(lt for lt in LEAVE_TYPES if lt.code == "ML")
    weeks = note_numbers(ml.note)
    if len(weeks) != 4 or int(weeks[0]) * 7 != ml.per_event_days:
        raise ValueError("maternity note no longer matches the documents: update hr.py")
    return ml


def ml_clause() -> int:
    """The section of the Leave Rules that holds maternity leave."""
    return FIRST_TYPE_SECTION + LEAVE_TYPES.index(_ml())


def _yes(flag: bool) -> str:
    return "Yes" if flag else "No"


def _entitlement(lt: LeaveType) -> str:
    if lt.per_event_days:
        return f"{lt.per_event_days} days per occasion"
    if lt.days_per_year:
        return f"{lt.days_per_year} days a year"
    return "As earned"


def _accumulation(lt: LeaveType) -> str:
    return f"up to {lt.max_accumulation} days" if lt.max_accumulation else "not accumulated"


def _comparison_table() -> str:
    rows = [
        "| Leave type | Regular staff | Contract staff | Entitlement | Accumulation |",
        "|---|---|---|---|---|",
    ]
    rows += [
        f"| {lt.name} ({lt.code}) | {_yes(lt.regular)} | {_yes(lt.contract)} | "
        f"{_entitlement(lt)} | {_accumulation(lt).capitalize()} |"
        for lt in LEAVE_TYPES
    ]
    return "\n".join(rows)


def _type_section(lt: LeaveType, n: int, *, amended: bool) -> str:
    who = (
        "regular and contract staff"
        if lt.regular and lt.contract
        else "regular staff only"
        if lt.regular
        else "contract staff only"
    )
    lines = [f"## {n}. {lt.name} ({lt.code})", ""]
    if lt.code == "ML":
        weeks = lt.per_event_days // 7
        if amended:
            lines += [
                f"{n}.1 Maternity leave with full pay of {lt.per_event_days} days "
                f"({weeks} weeks) is granted to a woman employee, regular or contract. "
                f"{lt.note}",
                "",
                f"{n}.2 This clause was substituted by Circular {CIRCULAR_NO} with effect from "
                f"{day(CIRCULAR_FROM)}. Contract staff are paid their full monthly contract "
                "remuneration during maternity leave.",
            ]
        else:
            lines += [
                f"{n}.1 Maternity leave with full pay of {lt.per_event_days} days "
                f"({weeks} weeks) is granted to a woman regular employee. "
                f"{lt.note.split('. ')[0]}.",
                "",
                f"{n}.2 Contract staff are not entitled to maternity leave under these Rules. The "
                "controlling officer may grant them leave without pay.",
            ]
        lines += [
            "",
            f"{n}.3 Maternity leave may be combined with earned leave or half pay leave where the "
            "employee is entitled to them. It is not debited to the leave account.",
        ]
        return "\n".join(lines)
    entitlement = (
        f"{lt.per_event_days} days on each occasion"
        if lt.per_event_days
        else f"{lt.days_per_year} days in a calendar year"
        if lt.days_per_year
        else "one day for each holiday worked"
    )
    lines += [
        f"{n}.1 Admissible to {who}. Entitlement: {entitlement}.",
        "",
        f"{n}.2 Accumulation: {_accumulation(lt)}. {lt.note}",
    ]
    return "\n".join(lines)


def _rules(*, amended: bool) -> str:
    regular = [lt for lt in LEAVE_TYPES if lt.regular]
    contract = [lt for lt in LEAVE_TYPES if lt.contract or (amended and lt.code == "ML")]
    if not amended:
        contract = [lt for lt in contract if lt.code != "ML"]
    intro_v = (
        f"Version 2, incorporating Circular {CIRCULAR_NO} with effect from {day(CIRCULAR_FROM)}."
        if amended
        else f"Version 1, in force from {day(RULES_V1_FROM)}."
    )
    sections = [
        f"HR Leave Rules 2024 of {ORG_NAME}. {intro_v} Issued by the General Manager (HR).",
        "",
        "## 1. Short title and application",
        "",
        "1.1 These Rules may be called the HR Leave Rules 2024.",
        "",
        f"1.2 They apply to regular employees of {ORG_SHORT} and to contract staff engaged by "
        f"{ORG_SHORT} on fixed-term contracts. Staff of outsourcing agencies are governed by the "
        "terms of their agency.",
        "",
        "## 2. General conditions",
        "",
        "2.1 Leave cannot be claimed as of right. The sanctioning authority may refuse or revoke "
        "leave in the interest of work, recording the reason.",
        "",
        "2.2 Leave is applied for and sanctioned in HRMS. The sanctioning authority is the "
        "employee's reporting officer; leave of more than 30 days at a time is sanctioned by the "
        "head of department.",
        "",
        "2.3 Field staff on the outage restoration roster must get leave approved before the "
        "roster is published, except in an emergency.",
        "",
        "2.4 Holidays and Sundays falling within a spell of earned leave or half pay leave count "
        "as leave; those within casual leave do not.",
        "",
        "## 3. Leave admissible to regular staff",
        "",
        "3.1 Regular staff may take: "
        + "; ".join(f"{lt.name} ({_entitlement(lt).lower()})" for lt in regular)
        + ".",
        "",
        "## 4. Leave admissible to contract staff",
        "",
        "4.1 Contract staff may take: "
        + "; ".join(f"{lt.name} ({_entitlement(lt).lower()})" for lt in contract)
        + ".",
        "",
        "4.2 Earned leave and half pay leave are not admissible to contract staff. Unused casual "
        "leave and sick leave are not encashed at the end of the contract.",
        "",
    ]
    for i, lt in enumerate(LEAVE_TYPES):
        sections += [_type_section(lt, FIRST_TYPE_SECTION + i, amended=amended), ""]
    n = FIRST_TYPE_SECTION + len(LEAVE_TYPES)
    el = next(lt for lt in LEAVE_TYPES if lt.code == "EL")
    sections += [
        f"## {n}. Encashment of earned leave",
        "",
        f"{n}.1 On retirement or death in service, earned leave at credit, up to the "
        f"accumulation limit of {el.max_accumulation} days, is encashed at the last basic pay "
        "plus dearness allowance.",
        "",
        f"## {n + 1}. Comparison of leave types",
        "",
        f"{n + 1}.1 The table summarises who may take each type of leave"
        + (" (contract staff maternity leave as amended by Circular " + CIRCULAR_NO + ")."
           if amended else "."),
        "",
        _comparison_table() if amended else _comparison_table_v1(),
    ]  # fmt: skip
    return "\n".join(sections) + "\n"


def _comparison_table_v1() -> str:
    return _comparison_table().replace(
        f"| {_ml().name} (ML) | Yes | Yes |", f"| {_ml().name} (ML) | Yes | No |"
    )


def leave_rules() -> list[Document]:
    v1 = Document(
        key=RULES_KEY,
        title=RULES_TITLE,
        collection="HR",
        audience=(ALL_STAFF,),
        effective_from=RULES_V1_FROM,
        language="en",
        body=_rules(amended=False),
        in_force=f"Version 1, in force from {day(RULES_V1_FROM)}.",
        source="templates/hr.py",
    )
    v2 = Document(
        key=RULES_KEY,
        title=RULES_TITLE,
        collection="HR",
        audience=(ALL_STAFF,),
        effective_from=CIRCULAR_FROM,
        language="en",
        body=_rules(amended=True),
        version=2,
        supersedes=f"{RULES_KEY}@1",
        in_force=f"Version 2, as amended by Circular {CIRCULAR_NO}, in force from "
        f"{day(CIRCULAR_FROM)}.",
        source="templates/hr.py",
    )
    return [v1, v2]


def circular() -> Document:
    ml = _ml()
    weeks = ml.per_event_days // 7
    numbers = note_numbers(ml.note)  # weeks first two, weeks from third, days worked, months
    body = f"""
{ORG_NAME}, Human Resources Department. Circular No. {CIRCULAR_NO}, dated
{day(CIRCULAR_DATE)}. Subject: Maternity leave for contract staff. Issued with the approval of the
Chief Executive Officer.

## 1. Background

1.1 Under clause {ml_clause()}.2 of the HR Leave Rules 2024 as first issued, contract
staff were not entitled to maternity leave and could only be granted leave without pay.

1.2 To bring contract staff in line with the Maternity Benefit Act and with regular staff, the
management has decided to extend paid maternity leave to them.

## 2. Entitlement of contract staff

2.1 A woman contract employee shall be granted maternity leave of {ml.per_event_days} days
({weeks} weeks) with full pay for each of the first two children.

2.2 From the third child, maternity leave is {numbers[1]} weeks with full pay.

2.3 To qualify, the contract employee must have worked for {numbers[2]} days in the
{numbers[3]} months immediately before the expected date of delivery.

2.4 Contract staff are paid their full monthly contract remuneration during maternity leave. The
leave is not debited to any other leave account.

## 3. Supersession

3.1 This circular supersedes clause {ml_clause()}.2 of the HR Leave Rules 2024 with
effect from {day(CIRCULAR_FROM)}. The HR Leave Rules 2024 are being reissued as version 2 with the
amended clause.

3.2 A contract employee on leave without pay for maternity on {day(CIRCULAR_FROM)} shall be paid
for the remaining period of the {weeks} weeks from that date.

## 4. Procedure

4.1 The employee applies in HRMS under leave type "Maternity Leave (ML)" with a medical
certificate stating the expected date of delivery, at least four weeks before the leave begins
where possible.

4.2 The reporting officer forwards the application to the HR Executive of the division, who
verifies the qualifying service from attendance records and sanctions the leave.

4.3 Questions on this circular may be raised with the HR department through the service desk.
"""
    return Document(
        key="hr-circular-c17-2025",
        title=CIRCULAR_TITLE,
        collection="HR",
        audience=(ALL_STAFF,),
        effective_from=CIRCULAR_FROM,
        language="en",
        body=body.strip() + "\n",
        source="templates/hr.py",
    )


def hindi_rules() -> Document:
    lines = [
        f"{ORG_NAME} के एचआर अवकाश नियम 2024 का हिंदी अनुवाद (संस्करण 2, परिपत्र {CIRCULAR_NO} सहित)। "
        "किसी भी विवाद की स्थिति में अंग्रेज़ी संस्करण मान्य होगा।",
        "",
        "## 1. लागू होना",
        "",
        f"1.1 ये नियम {ORG_SHORT} के नियमित कर्मचारियों और निश्चित अवधि के अनुबंध पर नियुक्त संविदा "
        "कर्मचारियों पर लागू होते हैं।",
        "",
        "1.2 अवकाश का आवेदन और स्वीकृति HRMS में होती है। अवकाश अधिकार के रूप में नहीं माँगा जा सकता।",
        "",
        "## 2. अवकाश के प्रकार",
        "",
    ]
    for i, lt in enumerate(LEAVE_TYPES, start=1):
        who = (
            "नियमित और संविदा दोनों कर्मचारी"
            if lt.regular and lt.contract
            else "केवल नियमित कर्मचारी"
            if lt.regular
            else "केवल संविदा कर्मचारी"
        )
        if lt.per_event_days:
            amount = f"प्रत्येक अवसर पर {lt.per_event_days} दिन"
        elif lt.days_per_year:
            amount = f"वर्ष में {lt.days_per_year} दिन"
        else:
            amount = "छुट्टी के दिन किए गए कार्य के बदले"
        limit = (
            f"अधिकतम संचय {lt.max_accumulation} दिन।" if lt.max_accumulation else "संचित नहीं होता।"
        )
        lines += [
            f"### 2.{i} {_HINDI_NAMES[lt.code]}",
            "",
            f"2.{i}.1 पात्र: {who}। पात्रता: {amount}। {limit}",
            "",
            f"2.{i}.2 {hindi_note(lt)}",
            "",
        ]
    ml = _ml()
    lines += [
        "## 3. संविदा कर्मचारियों का मातृत्व अवकाश",
        "",
        f"3.1 परिपत्र {CIRCULAR_NO} के अनुसार {day(CIRCULAR_FROM)} से संविदा महिला कर्मचारियों को "
        f"{ml.per_event_days} दिन ({ml.per_event_days // 7} सप्ताह) का पूर्ण वेतन सहित मातृत्व अवकाश "
        "मिलता है। अवकाश के दौरान पूरा मासिक संविदा पारिश्रमिक दिया जाता है।",
    ]
    return Document(
        key="hr-leave-rules-hi",
        title=HINDI_TITLE,
        collection="HR",
        audience=(ALL_STAFF,),
        effective_from=CIRCULAR_FROM,
        language="hi",
        body="\n".join(lines) + "\n",
        source="templates/hr.py",
    )


def hr_documents() -> list[Document]:
    return [*leave_rules(), circular(), hindi_rules()]
