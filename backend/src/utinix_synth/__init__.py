"""Synthetic utility data for development: one deterministic world, written to four databases.

Nothing here is real. The utility, its 200 staff and its 50,000 consumers are invented; place
names are real Odisha towns used as geography only. Every identifier that looks personal
(Aadhaar, phone, consumer number) comes from a documented synthetic pattern so leak scans can
find it (plan 03 section 4.6).

Layout:
    world/      the single source of truth: geography, tariffs, staff, consumers, history
    hrms/       HRMS database writer and the sync into Utinix identity
    billing/    billing database writer (network, billing, crm, itsm, procurement)
    trueread/   TrueRead meter-reading database writer
    corpus/     made-up policy documents published into Utinix knowledge
    db.py       connections to the sources server and the Utinix dev database

Owner: Bedrock (Lourdu Raju). Dev only: never deployed, never pointed at a real system.
"""
