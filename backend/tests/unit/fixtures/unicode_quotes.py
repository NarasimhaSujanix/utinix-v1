"""Unicode-trap fixtures for the quote verifier.

One (chunk, quote) pair per trap category. Each pair represents a case
where naive substring matching would reject a valid citation; the
normalization pass in ``internal/verification.py`` must accept them all.
"""

from __future__ import annotations

# BOM at the start of the chunk — Docling occasionally leaves these in.
BOM_CHUNK = "﻿Maternity leave is 180 days for eligible staff."
BOM_QUOTE = "180 days for eligible staff"

# Non-breaking spaces inside the chunk; the quote uses regular spaces.
NBSP_CHUNK = "Maternity leave is 180 days for eligible staff."
NBSP_QUOTE = "180 days for eligible staff"

# Curly quotes in the chunk; the quote (as the model emits it) is ASCII.
CURLY_CHUNK = "The “eligible staff” receive 180 days of maternity leave."
CURLY_QUOTE = 'The "eligible staff" receive 180 days of maternity leave.'

# En- and em-dashes in the chunk; the quote uses ASCII hyphens.
ENDASH_CHUNK = "Eligible staff — maternity leave – 180 days."
ENDASH_QUOTE = "Eligible staff - maternity leave - 180 days."
