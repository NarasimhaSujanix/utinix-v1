"""Answers that quote a user's chat file get Shield's answer checks like any answer (#594).

In the Lens file flow (#575) a chat's own file becomes evidence for a general question
(``source="user_file"``, titled "Your uploaded file: …"; never in the policy lane, ADR 0035).
The answer then goes through the same Shield gate as any answer: the harm check on answers
(`output_safety`) is log-only in P0 (ADR 0020), so a harmful-looking quote is recorded and the
answer still shown; when a ChangeRequest switches the check to enforce (I-9), it is refused.
A file gets no special mode: what the user uploaded is still model output once it is quoted.
"""

from __future__ import annotations

import dataclasses
from uuid import UUID, uuid4

import pytest

from tests.unit.test_api_chat import services
from utinix.api.wiring import UPLOAD_TITLE, ChatServices
from utinix.contracts.text import MaskedText
from utinix.shield.api import Shield, ShieldPorts
from utinix.shield.fakes import FakeClock, FakeDecisionSink, FakeSafetyClassifier
from utinix.shield.ports import Outcome, RailMode, SafetyLevel, SafetyResult
from utinix.vault.fakes import FakeAttachmentRepository, FakeChatFileStore
from utinix.vault.ports import ATTACHMENT_MIME, ChatFileChunk, NewAttachment, UploadedFile
from utinix.weave import Lane

FILE_TEXT = "the lineman threatened to kill the AE over the transfer"
VIOLENT = SafetyResult(SafetyLevel.UNSAFE, ("Violent",))


async def _chat_with_a_ready_file(shield: Shield) -> tuple[ChatServices, UUID]:
    base = await services()
    assert base.principal is not None
    attachments = FakeAttachmentRepository()
    files = FakeChatFileStore(attachments)
    chat = dataclasses.replace(
        base, file_flow="lens", attachments=attachments, chat_files=files, shield_engine=shield
    )
    who = chat.requester_for(base.principal)
    upload = UploadedFile(uuid4(), "b" * 64, 1000, "application/pdf", MaskedText("note.pdf"), False)
    files.add_upload(who, upload)
    chat_id = uuid4()
    new = NewAttachment(
        chat_id,
        upload.display_name,
        "pdf",
        ATTACHMENT_MIME["pdf"],
        1000,
        "b" * 64,
        upload.object_id,
    )
    await attachments.create(who, new)
    claimed = await files.claim_next("lens-1")
    assert claimed is not None
    chunk = ChatFileChunk(0, FILE_TEXT, ("Incident",), 1, (1.0,) + (0.0,) * 1023)
    assert await files.store_chunks("lens-1", claimed.attachment_id, [chunk])
    assert await attachments.mark_ready("lens-1", claimed.attachment_id, chunk_count=1)
    return chat, chat_id


@pytest.mark.parametrize(
    ("mode", "shown"),
    [(None, "allow"), (RailMode.ENFORCE, "block")],
    ids=["shadow-in-p0", "enforced-by-change-request"],
)
async def test_an_answer_quoting_a_chat_file_gets_the_answer_harm_check(
    mode: RailMode | None, shown: str
) -> None:
    sink, classifier = FakeDecisionSink(), FakeSafetyClassifier({"threatened to kill": VIOLENT})
    modes = {} if mode is None else {"output_safety": mode}
    shield = Shield(ShieldPorts(sink, FakeClock(), safety=classifier), modes)
    chat, chat_id = await _chat_with_a_ready_file(shield)
    assert chat.principal is not None
    ports = chat.ports_for(chat.principal, request_id=uuid4(), chat_id=chat_id)
    # A general question is answered from the chat's own files; policy never quotes them (ADR 0035).
    evidence = await ports.retriever.retrieve(
        query="what happened with the lineman",
        lane=Lane.OUT_OF_SCOPE,
        user_hash=b"h",
        groups=frozenset(),
        collections=frozenset(),
    )
    quoted = next(e for e in evidence if e.source == "user_file")
    assert quoted.title.startswith(UPLOAD_TITLE)
    assert ports.safety is not None, "the same Shield gate as any answer"

    verdict = await ports.safety.check_response(
        question="what happened with the lineman",
        answer=f"Your note says {quoted.text} [1].",
        request_id="r-1",
        assistant_id="hr",
    )

    assert verdict.outcome == shown
    assert ("response", "what happened with the lineman") in classifier.calls
    [record] = [r for r in sink.records if r.rail == "output_safety"]
    assert record.outcome is Outcome.BLOCK
    assert record.mode is (mode or RailMode.SHADOW)
