"""What is left out when a chat or a text is longer than the model can read."""

from __future__ import annotations

import pytest

from openjarvis.agents.context_fit import (
    QUESTION,
    fit,
    message_tokens,
    text_tokens,
    total_tokens,
)
from openjarvis.core.types import Document, Message, Role, ToolCall

SYSTEM = Message(role=Role.SYSTEM, content="You are Jarvis.")
FACT = "The committee agreed on several small changes to the reading list. "


def user(text: str, **metadata) -> Message:
    return Message(role=Role.USER, content=text, metadata=metadata)


def reply(text: str) -> Message:
    return Message(role=Role.ASSISTANT, content=text)


def tool_step(number: int, result: str) -> list[Message]:
    call = ToolCall(id=f"c{number}", name="file_read", arguments="{}")
    return [
        Message(role=Role.ASSISTANT, content="", tool_calls=[call]),
        Message(role=Role.TOOL, content=result, tool_call_id=call.id, name=call.name),
    ]


def chat(turns: int) -> list[Message]:
    messages = [SYSTEM]
    for turn in range(turns):
        messages += [user(f"Question {turn}"), reply(f"Answer {turn}. " + FACT * 5)]
    return messages


@pytest.mark.parametrize(
    ("text", "tokens"),
    [("", 0), ("hello there", 2), ("2026", 4), ("香港天氣", 4), ('{"a": 1}', 4)],
)
def test_text_tokens(text, tokens):
    assert text_tokens(text) == pytest.approx(tokens, abs=1)


def test_a_chat_that_fits_is_sent_as_it_is():
    messages = [*chat(3), user("And now?")]
    assert fit(messages, 16384).messages == messages


def test_the_oldest_exchanges_go_and_the_model_is_told():
    messages = [*chat(60), user("And now?")]
    fitted = fit(messages, 4096)
    assert total_tokens(fitted.messages) <= 4096 - 512
    assert fitted.messages[0] == SYSTEM
    assert fitted.messages[-1].content == "And now?"
    first = fitted.messages[1]
    assert first.role == Role.USER
    assert first.content.startswith("[Earlier messages of this chat are left out")
    assert fitted.question_left_out == 0
    assert messages[1].content == "Question 0"  # The caller's own are unchanged.


def test_the_start_stays_the_same_for_several_messages():
    """The engine then reads only what is new instead of the whole chat."""
    starts = []
    for turns in range(40, 60):
        fitted = fit([*chat(turns), user("And now?")], 4096)
        starts.append(fitted.messages[1].content)
    changes = sum(a != b for a, b in zip(starts, starts[1:]))
    assert changes <= 4


def test_tool_results_go_with_their_exchange():
    messages = [SYSTEM]
    for turn in range(40):
        steps = tool_step(turn, FACT * 3)
        messages += [user(f"Question {turn}"), *steps, reply("Done.")]
    fitted = fit([*messages, user("And now?")], 4096).messages
    assert fitted[1].role == Role.USER
    calls = {call.id for m in fitted for call in m.tool_calls or []}
    results = {m.tool_call_id for m in fitted if m.role == Role.TOOL}
    assert calls == results


def test_a_long_file_does_not_push_the_chat_out():
    messages = [*chat(3), user("What does it say?"), *tool_step(1, FACT * 3000)]
    fitted = fit(messages, 8192)
    assert total_tokens(fitted.messages) <= 8192 - 1024
    assert fitted.messages[1].content == "Question 0"
    result = fitted.messages[-1].content
    assert "% of this text is left out here" in result
    assert result.startswith(FACT.strip()) and result.strip().endswith(FACT.strip())


def test_several_long_results_share_the_room():
    steps = [m for n in range(4) for m in tool_step(n, FACT * 1000)]
    fitted = fit([SYSTEM, user("Compare them"), *steps], 8192)
    assert total_tokens(fitted.messages) <= 8192 - 1024
    sizes = [message_tokens(m) for m in fitted.messages if m.role == Role.TOOL]
    assert min(sizes) > 1000


@pytest.mark.parametrize("fact", [FACT, "委員會同意對閱讀清單作出幾項小修改。"])
def test_a_message_that_is_too_long_keeps_its_start_and_end(fact):
    text = f"Summarise this: {fact * 3000} What was agreed?"
    fitted = fit([*chat(3), user(text)], 8192)
    asked = fitted.messages[-1].content
    assert total_tokens(fitted.messages) <= 8192 - 1024
    assert "Summarise this:" in asked
    assert asked.endswith("What was agreed?")
    assert 0.5 < fitted.question_left_out < 1


def test_a_later_nudge_is_not_taken_for_the_question():
    question = user("Summarise this: " + FACT * 100, **{QUESTION: True})
    messages = [*chat(60), question, reply("Done!"), user("[Internal check]")]
    fitted = fit(messages, 4096).messages
    assert any("Summarise this:" in m.text for m in fitted)
    assert fitted[-1].content == "[Internal check]"


def test_the_tools_take_room_too():
    tools = [{"name": f"tool_{n}", "description": FACT} for n in range(100)]
    messages = [*chat(20), user("And now?")]
    assert len(fit(messages, 4096, tools=tools).messages) < len(messages)
    assert len(fit(messages, 4096).messages) == len(messages)


# ---- Attached files ----


def with_files(text: str, *files: str) -> Message:
    documents = [Document(f"{n}.txt", file) for n, file in enumerate(files)]
    message = user(text, **{QUESTION: text})
    message.documents = documents
    return message


def test_files_that_fit_are_not_touched():
    messages = [SYSTEM, with_files("What is this?", FACT * 20)]
    fitted = fit(messages, 16384)
    assert fitted.messages == messages and fitted.cut_documents == ()


def test_a_long_file_leaves_room_for_the_rest():
    messages = [SYSTEM, with_files("Who?", "A short one.", (FACT + "\n") * 2000)]
    messages += tool_step(1, FACT * 1000)
    fitted = fit(messages, 8192)
    assert total_tokens(fitted.messages) <= 8192 - 1024
    short, long = fitted.messages[1].documents
    assert short == messages[1].documents[0]
    assert fitted.cut_documents == (long,)
    assert 0.5 < long.left_out < 1
    assert text_tokens(long.text) > 2500
    assert fitted.messages[1].text == "Who?" and fitted.question_left_out == 0


def test_a_long_chat_keeps_the_file_it_is_about():
    file = FACT * 100
    messages = [SYSTEM, with_files("What is this?", file), reply("A list.")]
    messages += [*chat(80)[1:], user("And the last part?", **{QUESTION: "x"})]
    fitted = fit(messages, 8192)
    assert total_tokens(fitted.messages) <= 8192 - 1024
    assert "What is this?" not in [m.text for m in fitted.messages]
    first = fitted.messages[1]
    assert "Earlier messages" in first.text
    assert [d.text for d in first.documents] == [file]
    assert messages[1].documents and not messages[5].documents
