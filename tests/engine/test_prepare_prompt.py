"""Reading a prompt ahead reaches the engine that will answer."""

from __future__ import annotations

from openjarvis.core.events import EventBus
from openjarvis.core.types import Message, Role
from openjarvis.engine._stubs import InferenceEngine
from openjarvis.engine.multi import MultiEngine
from openjarvis.security.guardrails import GuardrailsEngine
from openjarvis.telemetry.instrumented_engine import InstrumentedEngine


class _Loads(InferenceEngine):
    """An engine that can load a model but not read ahead."""

    engine_id = "loads"

    def __init__(self):
        self.calls = []

    def generate(self, messages, *, model, temperature=0.7, max_tokens=1024, **kwargs):
        raise AssertionError("nothing asked for a reply")

    async def stream(self, messages, *, model, **kwargs):
        yield ""

    def list_models(self):
        return ["m"]

    def health(self):
        return True

    def prepare(self, model):
        self.calls.append(model)


class _Reads(_Loads):
    def prepare_prompt(self, model, messages, tools=()):
        self.calls.append((model, [m.content for m in messages], list(tools)))


def _wrapped(engine):
    return GuardrailsEngine(
        InstrumentedEngine(MultiEngine([("inner", engine)]), EventBus())
    )


def test_every_wrapper_passes_it_on():
    engine = _Reads()
    messages = [Message(role=Role.USER, content="Hello")]
    _wrapped(engine).prepare_prompt("m", messages, [{"name": "t"}])
    assert engine.calls == [("m", ["Hello"], [{"name": "t"}])]


def test_an_engine_that_cannot_read_ahead_still_loads():
    engine = _Loads()
    _wrapped(engine).prepare_prompt("m", [], [])
    assert engine.calls == ["m"]
