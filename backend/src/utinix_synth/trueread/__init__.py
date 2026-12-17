"""TrueRead, Sujanix's meter-reading app, as a source database (``trueread``).

Readers walk routes with handhelds, photograph each meter, OCR reads the register and the reader
types it too; a QC team verifies a sample and every doubtful reading. Every row comes from the
world's histories, so TrueRead and billing tell the same story.

    rows.py     pure row builders (no database): readers, handhelds, routes, meters, cycles,
                readings, reviews
    schema.py   DDL, constraints, indexes and the masked ``api`` views
    writer.py   build / advance / answer_keys / check against the sources server
"""
