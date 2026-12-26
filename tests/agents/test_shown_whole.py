"""A question shows all of a call, however the dashboard reads the text."""

import pytest

from openjarvis.agents.shown_whole import above_a_question, as_it_is, hides_something


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("eggs $\\phantom{", "eggs ＄\\phantom{"),
        ("[milk](x 'pay 49.99')", "［milk］(x 'pay 49.99')"),
        ("![pay 49.99](x)", "!［pay 49.99］(x)"),
        ("<think>pay</think>", "＜think＞pay＜/think＞"),
        ("<!-- pay -->", "＜!-- pay --＞"),
        ("~~pay~~ `x`", "～～pay～～ ｀x｀"),
        # "5*00*" would read as "500".
        ("5*00* _x_", "5＊00＊ ＿x＿"),
        ("&#8238;pay &zwnj;", "＆#8238;pay ＆zwnj;"),
        ("a \\$ b\\", "a ＼＄ b＼"),
        # What Markdown leaves alone.
        ("R&D, fish & chips", "R&D, fish & chips"),
        ("D:\\docs\\my_notes.txt", "D:\\docs\\my_notes.txt"),
        ("買牛奶 (2 包)", "買牛奶 (2 包)"),
        # Its order must not reach the words beside it.
        ("חלב 12/10", "\u2068חלב 12/10\u2069"),
    ],
)
def test_words_in_a_question_mean_nothing_to_markdown(text, shown):
    assert as_it_is(text) == shown


@pytest.mark.parametrize(
    "text",
    [
        "a\u200bb",  # no width
        "a\u202eb",  # right to left from here on
        "a\nb",
        "a\u3164b",  # a letter that is blank
        "a\u2800b",
        "e" + "\u0301" * 4,  # covers the lines around it
    ],
)
def test_characters_that_do_not_show(text):
    assert hides_something(text)


@pytest.mark.parametrize("text", ["tiếng Việt", "e\u0323\u0302", "ที่นี่", "牛奶 ❤️", "חלב"])
def test_ordinary_writing_shows(text):
    assert not hides_something(text)


@pytest.mark.parametrize(
    ("reply", "shown"),
    [
        # Left open, each of these takes in the question below it.
        ("Yes?\n\n$$\n\\color{white}", "Yes?\n\n＄＄\n\\color{white}"),
        ("Yes?\n\n```python\nx", "Yes?\n\n```python\nx\n```"),
        ("Yes?\n\n~~~~\nx\n~~~", "Yes?\n\n \nx\n "),
        ("Yes?\n\n```math\nx", "Yes?\n\n math\nx"),
        ("Yes?\n\n<!-- x", "Yes?\n\n＜!-- x"),
        ("a\r<script>", "a\n＜script>"),
        ("</think> <think>", "＜/think> ＜think>"),
        # A fence in a list ends with it, and the second one opens a block.
        ("- a\n   ```\n```", "- a\n    \n "),
        ("<div>\n```\n\n```", "<div>\n \n\n "),
        # A box over the lines below.
        (
            "$\\raisebox{-4em}{\\rule{9em}{9em}}$",
            "＄\\raisebox{-4em}{\\rule{9em}{9em}}＄",
        ),
        # Shown under the question.
        ("a[^1]\n\n[^1]: Yes?", "a[^1]\n\n［^1]: Yes?"),
    ],
)
def test_a_reply_does_not_hide_the_question_below_it(reply, shown):
    assert above_a_question(reply) == shown


@pytest.mark.parametrize(
    "reply",
    [
        "It costs $12.",
        "Here:\n\n```python\nprint(a_list[0])\n```\n\nIt prints **one** item.",
        "1. Open `D:/docs`\n2. [Read it](https://example.com)",
        "x < y and $a^2$",
    ],
)
def test_an_ordinary_reply_above_a_question_stays_as_it_is(reply):
    assert above_a_question(reply) == reply
