"""The utility's staff: about 200 people, the source of HRMS and (through sync) Utinix logins."""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Literal

from utinix_synth.world import ids, names
from utinix_synth.world.config import EMAIL_DOMAIN
from utinix_synth.world.geography import Network

Employment = Literal["regular", "contract"]
Status = Literal["active", "suspended", "left"]
OfficeLevel = Literal["hq", "division", "subdivision", "section"]


@dataclass(frozen=True, slots=True)
class Department:
    code: str
    name: str
    groups: tuple[str, ...]  # Utinix access groups every member gets


DEPARTMENTS: tuple[Department, ...] = (
    Department("MGMT", "Management", ("management", "approvers")),
    Department("COMM", "Commercial", ("commercial",)),
    Department("BILL", "Billing", ("billing", "commercial")),
    Department("HR", "Human Resources", ("hr",)),
    Department("REG", "Regulatory Affairs", ("regulatory",)),
    Department("OM", "Operations and Maintenance", ("field-staff",)),
    Department("SAFE", "Safety", ("safety", "field-staff")),
    Department("IT", "Information Technology", ("it",)),
    Department("PROC", "Procurement and Stores", ("procurement",)),
    Department("FIN", "Finance and Accounts", ("finance",)),
    Department("MR", "Meter Reading", ("meter-reading", "field-staff")),
    Department("CC", "Customer Care", ("customer-care",)),
    Department("LEGAL", "Legal", ("legal",)),
    Department("VIG", "Vigilance (Energy Theft)", ("vigilance", "field-staff")),
)

# (department, designation, grade, count, office level, employment)
_ROSTER: tuple[tuple[str, str, str, int, OfficeLevel, Employment], ...] = (
    ("MGMT", "Chief Executive Officer", "E9", 1, "hq", "regular"),
    ("MGMT", "Chief Operating Officer", "E8", 1, "hq", "regular"),
    ("MGMT", "Chief General Manager", "E8", 2, "hq", "regular"),
    ("COMM", "General Manager (Commercial)", "E7", 1, "hq", "regular"),
    ("COMM", "Deputy General Manager (Commercial)", "E6", 4, "division", "regular"),
    ("COMM", "Assistant Manager (Commercial)", "E3", 8, "subdivision", "regular"),
    ("COMM", "Commercial Assistant", "NE3", 7, "section", "contract"),
    ("BILL", "Manager (Billing)", "E5", 2, "hq", "regular"),
    ("BILL", "Billing Executive", "E2", 6, "division", "regular"),
    ("BILL", "Billing Assistant", "NE3", 8, "subdivision", "contract"),
    ("HR", "General Manager (HR)", "E7", 1, "hq", "regular"),
    ("HR", "Manager (HR)", "E5", 3, "hq", "regular"),
    ("HR", "HR Executive", "E2", 5, "division", "regular"),
    ("HR", "HR Assistant", "NE3", 3, "hq", "contract"),
    ("REG", "Deputy General Manager (Regulatory)", "E6", 1, "hq", "regular"),
    ("REG", "Manager (Regulatory)", "E5", 2, "hq", "regular"),
    ("REG", "Regulatory Analyst", "E2", 3, "hq", "regular"),
    ("OM", "Deputy General Manager (Electrical)", "E6", 4, "division", "regular"),
    ("OM", "Sub-divisional Officer", "E4", 12, "subdivision", "regular"),
    ("OM", "Junior Engineer", "E2", 12, "section", "regular"),
    ("OM", "Lineman", "NE2", 22, "section", "contract"),
    ("SAFE", "Manager (Safety)", "E5", 1, "hq", "regular"),
    ("SAFE", "Safety Officer", "E3", 4, "division", "regular"),
    ("IT", "Manager (IT)", "E5", 2, "hq", "regular"),
    ("IT", "IT Executive", "E2", 6, "hq", "regular"),
    ("IT", "Field IT Support", "NE3", 2, "division", "contract"),
    ("PROC", "Manager (Procurement)", "E5", 2, "hq", "regular"),
    ("PROC", "Procurement Executive", "E2", 4, "hq", "regular"),
    ("PROC", "Store Keeper", "NE3", 2, "division", "regular"),
    ("FIN", "General Manager (Finance)", "E7", 1, "hq", "regular"),
    ("FIN", "Manager (Accounts)", "E5", 3, "hq", "regular"),
    ("FIN", "Accounts Executive", "E2", 6, "division", "regular"),
    ("MR", "Meter Reading Supervisor", "E1", 4, "division", "regular"),
    ("MR", "Meter Reader", "NE1", 30, "section", "contract"),
    ("CC", "Manager (Customer Care)", "E5", 1, "hq", "regular"),
    ("CC", "Customer Care Executive", "NE3", 14, "division", "contract"),
    ("LEGAL", "Manager (Legal)", "E5", 1, "hq", "regular"),
    ("LEGAL", "Legal Officer", "E3", 3, "hq", "regular"),
    ("VIG", "Vigilance Officer", "E3", 4, "division", "regular"),
    ("VIG", "Vigilance Assistant", "NE2", 2, "division", "contract"),
)  # fmt: skip  -- 200 people


@dataclass(frozen=True, slots=True)
class Employee:
    index: int
    code: str  # KP00001
    given_name: str
    surname: str
    gender: Literal["M", "F"]
    department: str
    designation: str
    grade: str
    employment: Employment
    office_level: OfficeLevel
    office: str  # "HQ", a division, sub-division or section code
    division: str | None
    joined: date
    left: date | None
    status: Status
    manager: str | None  # employee code
    email: str
    mobile: str
    aadhaar: str  # HRMS only; never copied to Utinix
    languages: tuple[str, ...]
    birth_date: date

    @property
    def display_name(self) -> str:
        return f"{self.given_name} {self.surname}"

    @property
    def groups(self) -> tuple[str, ...]:
        dept = next(d for d in DEPARTMENTS if d.code == self.department)
        extra = ("approvers",) if self.grade in ("E6", "E7", "E8", "E9") else ()
        return tuple(dict.fromkeys(("all-staff", *dept.groups, *extra)))


def build_staff(
    rng: random.Random, network: Network, total: int, today: date
) -> tuple[Employee, ...]:
    """The roster, scaled to ``total`` (200 by default); offices follow the network."""
    roster = list(_ROSTER)
    scale = total / sum(r[3] for r in roster)
    offices: dict[OfficeLevel, list[tuple[str, str | None]]] = {
        "hq": [("HQ", None)],
        "division": [(d.code, d.code) for d in network.divisions],
        "subdivision": [(s.code, s.division) for s in network.subdivisions],
        "section": [(s.code, s.division) for s in network.sections],
    }
    people: list[Employee] = []
    heads: dict[str, str] = {}  # department -> most senior code
    for dept, designation, grade, count, level, employment in roster:
        n = max(1, round(count * scale))
        for k in range(n):
            i = len(people) + 1
            given, surname, gender = names.person(rng)
            office, division = offices[level][k % len(offices[level])]
            joined = today - timedelta(
                days=rng.randint(90, 30 * 365 if employment == "regular" else 6 * 365)
            )
            age_at_join = rng.randint(22, 40)
            languages = (
                ("or", "en")
                + (("hi",) if rng.random() < 0.6 else ())
                + (("bn",) if surname in names.BENGALI_SURNAMES else ())
            )
            code = ids.employee_code(i)
            anniversary = joined.replace(
                year=joined.year - age_at_join, day=min(joined.day, 28 if joined.month == 2 else 31)
            )  # a 29 February join date has no anniversary in most years
            born = anniversary - timedelta(days=rng.randint(0, 364))
            people.append(
                Employee(
                    index=i, code=code, given_name=given, surname=surname,
                    gender="F" if gender == "F" else "M", department=dept, designation=designation,
                    grade=grade, employment=employment, office_level=level, office=office,
                    division=division, joined=joined, left=None, status="active",
                    manager=heads.get(dept, "KP00001" if i != 1 else None),
                    email=f"{given.lower().replace(' ', '.')}.{surname.lower()}.{i}@{EMAIL_DOMAIN}",
                    mobile=ids.mobile(99_000 + i), aadhaar=ids.aadhaar(500_000 + i),
                    languages=languages,
                    birth_date=born,
                )
            )  # fmt: skip
            heads.setdefault(dept, code)
    return tuple(_attrition(rng, people, today))


def _attrition(rng: random.Random, people: list[Employee], today: date) -> list[Employee]:
    """A few people have left or are suspended; never the department heads."""
    heads = {p.manager for p in people}
    out: list[Employee] = []
    for p in people:
        roll = rng.random()
        if p.code not in heads and roll < 0.03:
            left = today - timedelta(days=rng.randint(10, 200))
            out.append(replace(p, status="left", left=max(left, p.joined + timedelta(days=30))))
        elif p.code not in heads and roll < 0.045:
            out.append(replace(p, status="suspended"))
        else:
            out.append(p)
    return out
