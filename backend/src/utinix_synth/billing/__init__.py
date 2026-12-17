"""Billing replica: the utility's SAP IS-U style system, as one Postgres database ``billing``.

Schemas: ``network`` (circle to DTR, feeder energy for AT&C), ``billing`` (tariffs, consumers,
meters, bills, payments, deposits, new connections, disconnection notices, vigilance), ``crm``
(complaints), ``itsm`` (IT incidents), ``procurement`` (vendors, the handheld tender, PO and
SLA). The ``api`` schema holds masked views, the only thing the reader login can select.

Entry points are in ``writer``: ``build``, ``advance``, ``answer_keys``, ``check``.

Owner: Bedrock (Lourdu Raju). Dev only.
"""
