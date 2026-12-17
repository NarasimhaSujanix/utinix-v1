"""HRMS: a SuccessFactors-like source database and the sync from it into Utinix identity.

    model.py    pure row builders (org structure, employees, job history, leave ledger)
    writer.py   the ``hrms`` database: build, live feed, answer keys, consistency checks
    sync.py     reads the ``api`` views as the reader login and upserts Utinix ``identity``

Raw personal data (Aadhaar, birth date, personal mobile, home address) lives only in the
``employee`` schema; the ``api`` views omit it and the sync never copies it (I-6). There is no
salary or payroll data at all.
"""
