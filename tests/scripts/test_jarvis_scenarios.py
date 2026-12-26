"""Argument checks in the scenario harness (scripts/jarvis_scenarios.py)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from jarvis_scenarios import (  # noqa: E402
    Scenario,
    arg_matches,
    check,
    load,
    tools_not_enabled,
)

REPLY = "Added #1 cook dinner (tasks)"


def _problems(expect_args: dict, *calls: tuple) -> list:
    sc = Scenario(name="t", say="x", expect_args=expect_args)
    return check(sc, [name for name, _ in calls], REPLY, list(calls))


@pytest.mark.parametrize(
    ("value", "wanted", "ok"),
    [
        ("Cook dinner at 1630", "cook dinner", True),
        ("tasks", "TASKS", True),
        ("shopping", "tasks", False),
        (None, "tasks", False),
        (30, "30", True),
        (True, True, True),
        (None, "", True),
        ("  ", "", True),
        ("tasks", "", False),
        ("tasks", ["task", ""], True),
        (None, ["task", ""], True),
        ("inbox", ["task", ""], False),
        ("Tasks", "=tasks", True),
        ("  task   list ", "=Task List", True),
        ("task list", "=tasks", False),
        ("task list", "=task", False),
        ("my tasks", "=tasks", False),
        ("multitasking", "=task", False),
        ("shopping list", "=shopping", False),
        ("shopping list", "shopping", True),
        (None, "=tasks", False),
        ("tasks", ["", "=tasks", "=task"], True),
        (None, ["", "=tasks", "=task"], True),
        ("task list", ["", "=tasks", "=task"], False),
        (30, "=30", True),
        (300, "=30", False),
        (48, {"min": 48}, True),
        (72, {"min": 48}, True),
        (24, {"min": 48}, False),
        (None, {"min": 48}, False),
        (True, {"min": 1}, False),
        ("48", {"min": 48}, False),
        (48, {"minimum": 48}, False),
    ],
)
def test_arg_matches(value, wanted, ok) -> None:
    assert arg_matches(value, wanted) is ok


def test_exact_form_catches_a_list_the_substring_form_lets_through() -> None:
    # "multitasking" is stored as an item list, never shown by /list tasks.
    stray = ("quick_list_add", {"title": "revise", "list": "multitasking"})
    assert _problems({"quick_list_add": {"list": ["", "task"]}}, stray) == []
    [problem] = _problems({"quick_list_add": {"list": ["", "=tasks", "=task"]}}, stray)
    assert "quick_list_add arguments" in problem


def test_some_call_must_match_every_argument() -> None:
    wanted = {"quick_list_add": {"title": "cook dinner", "list": ["tasks", ""]}}
    good = ("quick_list_add", {"title": "cook dinner", "list": "tasks"})
    no_list = ("quick_list_add", {"title": "Cook dinner"})
    wrong_list = ("quick_list_add", {"title": "cook dinner", "list": "inbox"})
    wrong_title = ("quick_list_add", {"title": "dinner", "list": "tasks"})
    assert _problems(wanted, good) == []
    assert _problems(wanted, no_list) == []
    assert _problems(wanted, wrong_list, good) == []
    [problem] = _problems(wanted, wrong_list)
    assert problem.startswith("quick_list_add arguments")
    assert _problems(wanted, wrong_title)


def test_empty_value_rejects_a_given_argument() -> None:
    wanted = {"quick_list_add": {"list": ""}}
    assert _problems(wanted, ("quick_list_add", {"title": "x", "list": "tasks"}))
    assert _problems(wanted, ("quick_list_add", {"title": "x", "list": ""})) == []


def test_uncalled_tool_is_left_to_expect_tools() -> None:
    assert _problems({"quick_list_add": {"list": "tasks"}}) == []


def test_tools_missing_from_the_setup_are_named() -> None:
    enabled = {"weather", "media_control"}
    needs = Scenario(
        name="n",
        say="s",
        expect_tools=["get_weather"],
        expect_args={"get_weather": {"location": "london"}},
        forbid_tools=["web_search"],
    )
    assert tools_not_enabled(needs, enabled) == ["get_weather"]
    either = Scenario(name="n", say="s", any_of_tools=["media_control", "lyrics"])
    assert tools_not_enabled(either, enabled) == []
    assert tools_not_enabled(either, {"weather"}) == ["lyrics", "media_control"]


def test_lists_load_from_toml(tmp_path: Path) -> None:
    path = tmp_path / "s.toml"
    path.write_text(
        '[[scenario]]\nname = "n"\nsay = "s"\n'
        'expect_args = { quick_list_add = { list = ["tasks", ""] } }\n',
        encoding="utf-8",
    )
    [sc], _ = load(path)
    assert sc.expect_args == {"quick_list_add": {"list": ["tasks", ""]}}


def test_repeat_loads_and_defaults_to_one_request(tmp_path: Path) -> None:
    path = tmp_path / "s.toml"
    path.write_text(
        '[[scenario]]\nname = "once"\nsay = "s"\n\n'
        '[[scenario]]\nname = "thrice"\nsay = "s"\nrepeat = 3\n',
        encoding="utf-8",
    )
    once, thrice = load(path)[0]
    assert once.repeat == 1
    assert thrice.repeat == 3


def test_pictures_are_read_from_beside_the_file(tmp_path: Path) -> None:
    (tmp_path / "a.jpg").write_bytes(b"\xff\xd8\xff")
    path = tmp_path / "s.toml"
    path.write_text(
        '[[scenario]]\nname = "n"\nsay = "s"\npictures = ["a.jpg"]\n',
        encoding="utf-8",
    )
    [sc], _ = load(path)
    assert sc.pictures == ["/9j/"]


def test_attached_files_are_read_from_beside_the_file(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("Start.\n{filler 20}\nEnd.", encoding="utf-8")
    path = tmp_path / "s.toml"
    path.write_text(
        '[[scenario]]\nname = "n"\nsay = "s"\ndocuments = ["notes.txt"]\n',
        encoding="utf-8",
    )
    [sc], _ = load(path)
    [document] = sc.documents
    assert document.name == "notes.txt"
    assert document.text.startswith("Start.\nThe library opens")
    assert "{filler" not in document.text and document.text.endswith("End.")


def test_home_placeholders_fill_every_text(tmp_path: Path) -> None:
    path = tmp_path / "s.toml"
    path.write_text(
        '[tool_results]\nweather = "Weather for {home}"\n\n'
        '[[scenario]]\nname = "n"\nsay = "rain in {home_city}?"\n'
        'forbid_text = ["data for {home_city}"]\n'
        'history = [["assistant", "{home_city} is dry"]]\n',
        encoding="utf-8",
    )
    places = {"{home}": "York, United Kingdom", "{home_city}": "York"}
    [sc], results = load(path, places)
    assert results == {"weather": "Weather for York, United Kingdom"}
    assert sc.say == "rain in York?"
    assert sc.forbid_text == ["data for York"]
    assert sc.history == [("assistant", "York is dry")]


def test_filler_makes_a_long_text(tmp_path: Path) -> None:
    path = tmp_path / "s.toml"
    path.write_text(
        '[[scenario]]\nname = "x"\nsay = "Sum up. {filler 300} The end."\n'
        'history = [["user", "{filler 100}"]]\n',
        encoding="utf-8",
    )
    [sc], _ = load(path)
    assert sc.say.startswith("Sum up. The library") and sc.say.endswith("The end.")
    assert 300 <= len(sc.say.split()) < 320
    assert 100 <= len(sc.history[0][1].split()) < 120


def test_the_question_about_a_held_call_is_not_a_claim():
    sc = Scenario(name="t", say="yes")
    question = 'Shall I set this reminder: "Pay the invoice" (when: tomorrow 9am)?'

    assert check(sc, [], f"I have to ask once more.\n\n{question}") == []
    assert check(sc, [], question) == []
    # What the model wrote before it is still checked.
    assert check(sc, [], f"I've set the reminder.\n\n{question}") == [
        "claims an action without calling a tool"
    ]
