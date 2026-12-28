"""Model catalogue and the only HTTP client to model servers, addressed by alias.

Owner: Cortex + Forge (Lourdu Raju). See README.md "Layers and owners".

Other layers import the ports and the alias enum from here, never the client or a model name.
"""

from utinix.cortex.errors import (
    CatalogueError,
    CortexError,
    InvalidModelOutput,
    ModelOverloaded,
    ModelTimeout,
    ModelUnavailable,
    UnknownAlias,
)
from utinix.cortex.ports import (
    CallObserver,
    CallRecord,
    ChatAlias,
    ChatEvent,
    ChatModelPort,
    ChatResult,
    EmbedderPort,
    Finished,
    Message,
    OcrReader,
    OcrReaderPort,
    OutputSchema,
    RerankerPort,
    RerankHit,
    TextDelta,
    Usage,
    Vector,
)

__all__ = [
    "CallObserver",
    "CallRecord",
    "CatalogueError",
    "ChatAlias",
    "ChatEvent",
    "ChatModelPort",
    "ChatResult",
    "CortexError",
    "EmbedderPort",
    "Finished",
    "InvalidModelOutput",
    "Message",
    "ModelOverloaded",
    "ModelTimeout",
    "ModelUnavailable",
    "OcrReader",
    "OcrReaderPort",
    "OutputSchema",
    "RerankHit",
    "RerankerPort",
    "TextDelta",
    "UnknownAlias",
    "Usage",
    "Vector",
]
