"""A held call is released by a plain yes and by nothing else."""

from __future__ import annotations

import time

import pytest

from openjarvis.agents import held_calls
from openjarvis.core.types import ToolCall

QUESTION = 'Shall I set this reminder: "Call mum" (when: 17:00)?'
CALL = ToolCall(id="c1", name="reminder_set", arguments='{"text": "Call mum"}')


@pytest.fixture(autouse=True)
def _nothing_held():
    held_calls.clear()
    yield
    held_calls.clear()


@pytest.mark.parametrize(
    "text",
    [
        "yes",
        "Yes.",
        "YES!",
        "yes please",
        "Yes, please.",
        "yeah ok",
        "ok",
        "okay, go ahead",
        "sure",
        "please do",
        "do it",
        "go ahead",
        "ok thanks",
        "好",
        "好的",
        "好啊",
        "係",
        "是的",
        "對",
        "可以",
        "得",
        "要",
        "冇問題",
        "沒問題",
        "唔該",
        "好，唔該",
        "ok啦",
        "y",
        "k",
        "fine",
        "that's fine",
        "sure thing",
        "do it please",
        "無問題",
        "當然",
        "唔該晒",
        "麻煩你啦",
        "好 thanks",
    ],
)
def test_a_plain_yes(text):
    assert held_calls.says_yes(text)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "no",
        "not now",
        "actually no",
        "yes no",
        "I'd rather not",
        "please don't",
        "Don’t",
        "ok not now",
        "hmm",
        "later",
        "maybe later",
        "wait",
        "nevermind",
        "interesting",
        "go on",
        "tell me more",
        "summarise the rest",
        "who sent it",
        "thanks",
        "thank you",
        "ok?",
        "yes, but at 10",
        "yes and email it to Sam",
        "ok what else does it say",
        "okay so",
        "唔好",
        "唔使",
        "不用",
        "不要",
        "不好",
        "不是",
        "不可以",
        "不行",
        "唔得",
        "唔係",
        "好唔好",
        "可以唔好",
        "暫時唔使",
        "而家唔好",
        "遲啲先",
        "等等",
        "多謝",
        "謝謝",
    ],
)
def test_anything_else_is_not_a_yes(text):
    assert not held_calls.says_yes(text)


@pytest.mark.parametrize(
    ("text", "rest"),
    [
        ("yes, add it", "add it"),
        ("Yes please, add it to my list.", "add it to my list"),
        ("ok then", "then"),
        ("yes, but at 10", "but at 10"),
        ("好，加啦", "加啦"),
        ("可以，設定提醒", "设定提醒"),
    ],
)
def test_what_a_message_says_after_its_yes(text, rest):
    assert held_calls.split_yes(text) == (True, rest)


@pytest.mark.parametrize("text", ["add it", "no", "wait", "yes?", "得唔得？", "唔好"])
def test_a_message_that_does_not_begin_with_a_yes(text):
    assert not held_calls.split_yes(text)[0]


@pytest.mark.parametrize(
    "text",
    [
        "cancel that",
        "Cancel it.",
        "forget it",
        "stop",
        "leave it",
        "never mind",
        "nevermind",
        "don't bother",
        "算啦",
        "算了",
        "取消",
        "停",
        "唔好理",
    ],
)
def test_never_mind(text):
    assert held_calls.never_mind(text)
    assert not held_calls.says_yes(text)


@pytest.mark.parametrize(
    "text",
    ["yes, cancel it", "cancel the reminder", "stop the music", "yes", "停止音樂"],
)
def test_more_than_never_mind(text):
    assert not held_calls.never_mind(text)


def test_a_call_is_kept_for_its_chat_until_the_next_message_there():
    held_calls.hold("chat-1", QUESTION, [CALL])

    assert held_calls.take("chat-2", f"It opens in March.\n\n{QUESTION}") == ()
    assert held_calls.take("chat-1", f"It opens in March.\n\n{QUESTION}") == (CALL,)
    assert held_calls.take("chat-1", f"It opens in March.\n\n{QUESTION}") == ()


def test_a_message_after_another_reply_ends_it():
    held_calls.hold("chat-1", QUESTION, [CALL])

    assert held_calls.take("chat-1", "It opens in March.") == ()
    assert held_calls.take("chat-1", QUESTION) == ()


def test_the_question_has_to_end_the_reply():
    for reply in (
        'Shall I set this reminder: "Pay 49.99"?',
        # Part of a line is not the question, and neither is a line further up.
        f"He wrote: {QUESTION}",
        f"{QUESTION}\nIs that all?",
    ):
        held_calls.hold("", QUESTION, [CALL])
        assert held_calls.take("", reply) == ()
        # Without a chat ID that reply is taken to be from another chat.
        assert held_calls.take("", f"OK.\n\n{QUESTION}\n") == (CALL,)


def test_one_call_is_kept_for_a_chat():
    other = ToolCall(id="c2", name="open_on_pc", arguments='{"target": "D:/docs"}')
    held_calls.hold("chat-1", QUESTION, [CALL])
    held_calls.hold("chat-1", "Shall I open this: D:/docs?", [other])

    assert held_calls.take("chat-1", "Shall I open this: D:/docs?") == (other,)
    assert held_calls.take("chat-1", QUESTION) == ()


def test_a_call_is_kept_for_ten_minutes(monkeypatch):
    held_calls.hold("chat-1", QUESTION, [CALL])
    held_calls.hold("", QUESTION, [CALL])
    later = time.monotonic() + 601
    monkeypatch.setattr(time, "monotonic", lambda: later)

    assert held_calls.take("chat-1", QUESTION) == ()
    assert held_calls.take("", QUESTION) == ()
    assert held_calls.take("", QUESTION) == ()
