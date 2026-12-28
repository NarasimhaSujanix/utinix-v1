"""More label, mobile and glued layouts, ported from the hybrid pipeline (#93, I-6).

Second half of the labelled-identifier tests (see ``test_labels.py`` for the helpers).
"""

from __future__ import annotations

import re

import pytest

from tests.unit.shield.test_labels import no_long_digits, scrub

MASKED_R2 = [
    "Aadhaar 2345\u00b76789\u00b70124",
    "Aadhaar 2345,6789,0124",
    "Aadhaar 2345:6789:0124",
    "Aadhaar 2345 | 6789 | 0124",
    "Aadhaar 23 4567 8901 24",
    "AadhaarNo234567890124",
    "UID234567890124",
    "VID 1234 5678 9012 3456",
    "Ramesh Kumar 98765 43210 Hyderabad",
    "Mobile number registered with the DISCOM for alerts: 98765 43210",
    "M: 98765 43210",
    "Field staff 9876 543 210 north",
    "Lineman 98 47 61 32 10 east",
    "Mobile +91 (987) 654 3210",
    "Consumer No.:- 12345678",
    "Consumer No :- 12345678",
    "Consumer No. (USC): 12345678",
    "Consumer No (as on bill): 12345678",
    "Consumer No. is 12345678",
    "Consumer No. = 12345678",
    "Consumer No. 12 34 56 78",
    "Consumer No: KA1234567",
    "Consumer No: 123456A",
    "Consumer Number: RRCD12345",
    "IVRS No. N3456789012",
    "Cons. No. 12345678",
    "Service No.: 1-234-56789",
    "Service Connection No. 1234 5 6789",
    "PAN ABCPE/1234/F",
]


@pytest.mark.parametrize("raw", MASKED_R2)
def test_round2_identifier_formats_are_masked(raw: str) -> None:
    masked, hits = scrub(raw)
    assert hits == 1, (raw, masked)
    assert no_long_digits(masked), (raw, masked)
    assert "KA1234567" not in masked
    assert "RRCD12345" not in masked
    assert "123456A" not in masked
    assert "N3456789012" not in masked


FIELD_LABELS = [
    "consumer_no: 12345678", "Consumer_No: 12345678", "CONSUMER-NO: 12345678",
    "consumerNo: 12345678", "service-no: 1234567", "serviceNo: 1234567", "sc_no 7654321",
    "SC_NO: 7654321", "<sc_no>7654321</sc_no>", '"consumer_no": "KA1234567"',
    '"service_no":"TS1234567"', "usc_no=1234567", "ivrs-no: N345678",
    "serviceConnectionNo: 12345678", "service_connection_no: 12345678",
    'sc_no="7654321"',
]  # fmt: skip


@pytest.mark.parametrize("raw", FIELD_LABELS)
def test_snake_kebab_and_camel_labels_mask_in_plain_text(raw: str) -> None:
    out, count = scrub(raw)
    assert count == 1, out
    assert not re.search(r"[0-9]{5}", out), out


GLUED = [
    ("ramesh9876543210@gmail.com", "9876543210"), ("Mob9876543210", "9876543210"),
    ("MobileNo9876543210", "9876543210"), ("PANABCPD1234E", "ABCPD1234E"),
    ("Ph:9876543210", "9876543210"), ("contactNo.9876543210", "9876543210"),
    ("Mob+919876543210", "9876543210"), ("Mob09876543210", "9876543210"),
    ("cell91-9876543210", "9876543210"), ("rao.k98765 43210@yahoo.in", "43210"),
    ("PanNo:abcpd1234e", "abcpd1234e"), ("myPAN-ABCPE1234F", "ABCPE1234F"),
    ("PAN ABCPE1234F", "ABCPE1234F"), ("RameshABCPE1234F PAN", "ABCPE1234F"),
    ("Aadhaar ab234567890124", "234567890124"), ("xy2345 6789 0124 zz", "6789"),
    ("UID-no2345-6789-0124", "6789"), ("INV9876543210X", "9876543210"),
]  # fmt: skip


@pytest.mark.parametrize(("raw", "secret"), GLUED)
def test_identifiers_glued_to_letters_are_masked(raw: str, secret: str) -> None:
    out, count = scrub(raw)
    assert count >= 1, out
    assert secret not in out, out


@pytest.mark.parametrize(
    "raw", ["Aadhaar 1234 5678 9012", "UID: 0123-4567-8901", "VID 1234 5678 9012 3456"]
)
def test_labelled_aadhaar_starting_0_or_1_is_masked(raw: str) -> None:
    masked, hits = scrub(raw)
    assert hits == 1, masked
    assert no_long_digits(masked), masked
