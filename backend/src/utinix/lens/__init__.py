"""Ingestion: detect a stored object's type, extract it to a normalized document, screen it
for prompt injection, mask identifiers, chunk with provenance, embed and store.

Lens owns the ingest path only. Retrieval, reranking and context packing are a later phase
and deliberately absent here; the public surface is `utinix.lens.api`.

Owner: Lens (Narashimha). See README.md "Layers and owners".
"""
