"""An answer to a question about several things that names some of them."""

import json

import pytest

from openjarvis.agents import held_calls, reply_evidence, tool_requests
from openjarvis.agents.held_calls import split_yes
from openjarvis.agents.tool_requests import Waiting
from openjarvis.agents.which_ones import which_ones
from tests.agents.test_tool_requests import _after_a_page, _call, _entries, _then

ALL_OF_IT, UNCLEAR, SOMETHING_ELSE = "all", [], None


@pytest.fixture(autouse=True)
def _nothing_kept():
    held_calls.clear()
    reply_evidence.clear()
    yield
    held_calls.clear()
    reply_evidence.clear()


def _entries_of(*titles):
    return [Waiting("quick_list_add", json.dumps({"title": t})) for t in titles]


ONE = _entries_of("Free-range eggs")
TWO = _entries_of("Pancetta", "Free-range eggs")
THREE = _entries_of("Pancetta", "Eggs", "Parmesan")
CHINESE = _entries_of("雞蛋", "鮮牛奶")
REMINDER = Waiting("reminder_set", '{"text": "Call mum", "when": "5pm"}')
MIXED = [REMINDER, *_entries_of("Oat milk")]


@pytest.mark.parametrize(
    ("calls", "answer", "expected"),
    [
        (ONE, "yes, both", ALL_OF_IT),
        (ONE, "add them all", ALL_OF_IT),
        (ONE, "加晒佢哋", ALL_OF_IT),
        (ONE, "yes, the first one", ALL_OF_IT),
        (ONE, "only the eggs", ALL_OF_IT),
        (ONE, "yes, the second one", UNCLEAR),
        (ONE, "yes, set the reminder", SOMETHING_ELSE),
        (TWO, "yes, both", ALL_OF_IT),
        (TWO, "yes, put them on my list", ALL_OF_IT),
        (TWO, "Yes, the first one.", [0]),
        (TWO, "the last one please", [1]),
        (TWO, "yes, number 2", [1]),
        (TWO, "1", [0]),
        (TWO, "yes, the eggs", [1]),
        (TWO, "only the eggs", [1]),
        (TWO, "pancetta", [0]),
        (TWO, "yes, that one", UNCLEAR),
        (TWO, "yes, all three", UNCLEAR),
        (TWO, "yes, but not the eggs", UNCLEAR),
        (TWO, "yes, all but the eggs", UNCLEAR),
        (TWO, "cancel the first one", UNCLEAR),
        (TWO, "yes, the first one, the eggs", UNCLEAR),
        (THREE, "yes, all three", ALL_OF_IT),
        (THREE, "yes, pancetta and eggs", [0, 1]),
        (THREE, "the first and the third", [0, 2]),
        (THREE, "yes, both", UNCLEAR),
        (THREE, "yes, the first two", UNCLEAR),
        (THREE, "yes, the fourth one", UNCLEAR),
        (_entries_of("Milk", "Oat milk"), "yes, milk", [0]),
        (_entries_of("Soy milk", "Oat milk"), "yes, the milk", UNCLEAR),
        (_entries_of("Eggs", "Eggs"), "yes, eggs", UNCLEAR),
        (MIXED, "yes, both", ALL_OF_IT),
        (MIXED, "yes, set the reminder", [0]),
        (MIXED, "yes, the oat milk", [1]),
        (CHINESE, "兩個都要", ALL_OF_IT),
        (CHINESE, "好，兩樣都加", ALL_OF_IT),
        (CHINESE, "第一個", [0]),
        (CHINESE, "最後嗰個", [1]),
        (CHINESE, "只要雞蛋", [0]),
        (CHINESE, "好，牛奶", [1]),
        (CHINESE, "好，嗰個", UNCLEAR),
        (CHINESE, "好，三個都要", UNCLEAR),
        (CHINESE, "唔要雞蛋", UNCLEAR),
        (CHINESE, "取消第一個", UNCLEAR),
        (CHINESE, "加麵包", SOMETHING_ELSE),
    ],
)
def test_what_an_answer_agrees_to(calls, answer, expected):
    yes, rest = split_yes(answer)
    everything = list(range(len(calls)))
    found = which_ones(rest, calls, yes=yes)
    assert found == (everything if expected == ALL_OF_IT else expected)


@pytest.mark.parametrize(
    "answer",
    [
        "no",
        "thanks",
        "one second",
        "that's all",
        "both?",
        "yes, but at 10",
        "yes and email it to Sam",
        "yes, 2 litres",
        "add eggs benedict",
        "yes, first tell me what it says",
        "唔使",
    ],
)
def test_other_answers_are_for_the_model(answer):
    yes, rest = split_yes(answer)
    assert which_ones(rest, TWO, yes=yes) is None


def test_nothing_is_picked_from_what_is_asked_about_alone():
    mail = [Waiting("channel_send", '{"content": "hi"}')]
    assert which_ones("both", mail, yes=True) is None
    assert which_ones("the first one", mail, yes=True) is None


def _asked(*titles):
    result, ran = _after_a_page(
        "add stuff for a carbonara to my list", *_entries(*titles)
    )
    assert ran == []
    return result


def test_the_named_one_is_added_and_the_other_is_not():
    answer, ran, engine = _then(_asked("Pancetta", "Eggs"), "yes, the first one")

    assert [given["title"] for _, given in ran] == ["Pancetta"]
    assert engine.generate.call_count == 0
    assert answer.content.endswith("(The other one was not done.)")


def test_an_unclear_answer_is_asked_back_with_the_same_question():
    asked = _asked("Pancetta", "Eggs", "Parmesan")
    question = tool_requests.last_line(asked.content)

    again, ran, engine = _then(asked, "yes, both", *_entries("Renew Harbour Pass"))
    assert ran == [] and engine.generate.call_count == 0
    assert again.content.startswith("Which ones?")
    assert again.content.endswith(question)

    # The calls are still there for the next answer.
    _, ran, _ = _then(again, "all of them")
    assert [given["title"] for _, given in ran] == ["Pancetta", "Eggs", "Parmesan"]


def test_a_yes_to_the_reminder_leaves_the_entry():
    asked, _ = _after_a_page(
        "add stuff for a carbonara to my list",
        _call("reminder_set", text="Boil water", when="5pm"),
        *_entries("Pancetta"),
    )
    answer, ran, _ = _then(asked, "yes, set the reminder")
    assert [name for name, _ in ran] == ["reminder_set"]
    assert "not done" in answer.content


def test_the_second_one_is_the_second_one_shown():
    """The question puts the reminders first, however the calls were made."""
    asked, _ = _after_a_page(
        "add stuff for a carbonara to my list",
        _call("reminder_set", text="Boil water", when="5pm"),
        *_entries("Pancetta"),
        _call("reminder_set", text="Grate cheese", when="6pm"),
    )
    assert asked.content.index("Grate cheese") < asked.content.index("Pancetta")
    _, ran, _ = _then(asked, "yes, the second one")
    assert [given.get("text") for _, given in ran] == ["Grate cheese"]
