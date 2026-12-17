"""Generated documents: every one that states a number from ``world/tariff.py`` or ``facts.py``."""

from __future__ import annotations

from utinix_synth.corpus.model import Document
from utinix_synth.corpus.templates.hr import hr_documents
from utinix_synth.corpus.templates.procurement import procurement_documents
from utinix_synth.corpus.templates.supply import supply_code
from utinix_synth.corpus.templates.tariff import tariff_documents
from utinix_synth.corpus.templates.trueread import trueread_documents


def generated_documents() -> list[Document]:
    return [
        *tariff_documents(),
        supply_code(),
        *hr_documents(),
        *procurement_documents(),
        *trueread_documents(),
    ]
