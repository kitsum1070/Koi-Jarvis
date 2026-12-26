"""Tests for quick commands and the reply evidence they leave behind."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest

from openjarvis.agents import reply_evidence
from openjarvis.agents._stubs import AgentContext
from openjarvis.agents.orchestrator import OrchestratorAgent
from openjarvis.agents.quick_commands import (
    complete_arguments,
    match_lyrics_question,
    match_quick_command,
)
from openjarvis.core.types import Message, Role, ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec


@pytest.mark.parametrize(
    "text, tool, args",
    [
        ("pause", "media_control", {"action": "pause"}),
        ("Jarvis, skip this song please", "media_control", {"action": "next"}),
        ("previous song", "media_control", {"action": "previous"}),
        ("what's playing?", "media_control", {"action": "status"}),
        ("who sings this", "media_control", {"action": "status"}),
        ("set volume to 30%", "media_control", {"action": "set_volume", "level": 30}),
        ("turn it down", "media_control", {"action": "volume_down"}),
        ("mute", "media_control", {"action": "mute"}),
        ("vc", "start_voice_clip", {}),
        ("stop voice clip", "stop_voice_clip", {}),
        ("my reminders", "reminder_list", {}),
        ("hide lyrics", "lyrics", {"action": "hide"}),
        ("lyrics off", "lyrics", {"action": "hide"}),
        ("show lyrics", "lyrics", {"action": "show"}),
        ("lyrics on", "lyrics", {"action": "show"}),
        ("lyrics are late", "lyrics", {"action": "earlier", "seconds": 0.5}),
        (
            "lyrics are half a second late",
            "lyrics",
            {"action": "earlier", "seconds": 0.5},
        ),
        (
            "the lyrics are 2 seconds early",
            "lyrics",
            {"action": "later", "seconds": 2.0},
        ),
        (
            "lyrics are early by 1.5 seconds",
            "lyrics",
            {"action": "later", "seconds": 1.5},
        ),
        ("wrong lyrics", "lyrics", {"action": "wrong"}),
        ("these are the wrong lyrics", "lyrics", {"action": "wrong"}),
        (
            "these arent even the right lyrics for this song",
            "lyrics",
            {"action": "wrong"},
        ),
        ("those aren't the correct lyrics", "lyrics", {"action": "wrong"}),
        ("the lyrics are wrong for this song", "lyrics", {"action": "wrong"}),
        ("show the full lyrics", "lyrics", {"action": "full"}),
        ("lyrics for this song", "lyrics", {"action": "full"}),
        (
            "what are the lyrics to the song that's playing?",
            "lyrics",
            {"action": "full"},
        ),
        (
            "Show me the lyrics to Paper Moon by The Lanterns",
            "lyrics",
            {"action": "find", "title": "paper moon by the lanterns"},
        ),
        ("lyrics of 晴天", "lyrics", {"action": "find", "title": "晴天"}),
        (
            "Remind me to cook dinner at 1630",
            "reminder_set",
            {"text": "cook dinner", "when": "at 1630"},
        ),
        (
            "Remind me to pay Rent on 1 January at 9am.",
            "reminder_set",
            {"text": "pay Rent", "when": "on 1 january at 9am"},
        ),
        (
            "Remind me tomorrow to call Mum at 5pm please",
            "reminder_set",
            {"text": "call Mum", "when": "tomorrow at 5pm"},
        ),
        # The tool refuses this, so the user gets the same answer every time.
        (
            "remind me to stretch every hour",
            "reminder_set",
            {"text": "stretch", "when": "every hour"},
        ),
        (
            "Remind me to take my pills every day at 9am",
            "reminder_set",
            {"text": "take my pills", "when": "every day at 9am"},
        ),
        (
            "Remind me every Monday and Thursday to call Mum at 6pm",
            "reminder_set",
            {"text": "call Mum", "when": "every monday and thursday at 6pm"},
        ),
        (
            "Snooze",
            "reminder_set",
            {"text": "last", "when": "10 minutes", "snooze": True},
        ),
        (
            "snooze it for an hour please",
            "reminder_set",
            {"text": "last", "when": "for an hour", "snooze": True},
        ),
        (
            "snooze the dinner reminder until 5pm",
            "reminder_set",
            {"text": "dinner", "when": "until 5pm", "snooze": True},
        ),
        (
            "snooze reminder 5",
            "reminder_set",
            {"text": "5", "when": "10 minutes", "snooze": True},
        ),
        (
            "Remind me to ring Mum, Dad and Gran every sunday at 11am",
            "reminder_set",
            {"text": "ring Mum, Dad and Gran", "when": "every sunday at 11am"},
        ),
        (
            "remind me again in 20 minutes",
            "reminder_set",
            {"text": "last", "when": "in 20 minutes", "snooze": True},
        ),
        ("TODO: Buy Milk", "quick_list_add", {"title": "Buy Milk"}),
        ("make a note to buy milk", "quick_list_add", {"title": "buy milk"}),
        (
            "Note: the wifi code is 1234.",
            "quick_list_add",
            {"title": "the wifi code is 1234.", "list": "notes"},
        ),
        (
            "note to self: ask Dana about the slides",
            "quick_list_add",
            {"title": "ask Dana about the slides", "list": "notes"},
        ),
        ("show my notes", "quick_list_show", {"list": "notes"}),
        (
            "Add Oat Milk to my shopping list please",
            "quick_list_add",
            {"title": "Oat Milk", "list": "shopping list"},
        ),
        ("add ring the bank to my tasks", "quick_list_add", {"title": "ring the bank"}),
        (
            "pop finish the NLP coursework on my tasks would you",
            "quick_list_add",
            {"title": "finish the NLP coursework"},
        ),
        (
            "put oat milk on the shopping list for me",
            "quick_list_add",
            {"title": "oat milk", "list": "shopping list"},
        ),
        # With a time, what is noted down is a reminder.
        (
            "todo: call Mum at 5pm",
            "reminder_set",
            {"text": "call Mum", "when": "at 5pm"},
        ),
        (
            "Don't let me forget to pay the rent on 1 January at 9am",
            "reminder_set",
            {"text": "pay the rent", "when": "on 1 january at 9am"},
        ),
        (
            "reminder: stretch every weekday at 11am",
            "reminder_set",
            {"text": "stretch", "when": "every weekday at 11am"},
        ),
    ],
)
def test_matches(text, tool, args):
    command = match_quick_command(text)
    assert command is not None
    assert (command.tool, command.arguments) == (tool, args)


@pytest.mark.parametrize(
    "text, title, list_name",
    [
        (
            "note: the wifi password is Hunter2!",
            "the wifi password is Hunter2!",
            "notes",
        ),
        ("note: password=Abc123?", "password=Abc123?", "notes"),
        ("note: the bin code is 12.", "the bin code is 12.", "notes"),
        ("note: call the bank now", "call the bank now", "notes"),
        (
            "note: Sarah\u2019s locker code is AbC9",
            "Sarah\u2019s locker code is AbC9",
            "notes",
        ),
        ("note: Dana's code, then mine: X,y", "Dana's code, then mine: X,y", "notes"),
        ("Koi, note: Please Please Me", "Please Please Me", "notes"),
        ("todo: write thank you", "write thank you", None),
        ("todo: ask Sam to sign for me", "ask Sam to sign for me", None),
        ("Jarvis, please todo: Email Koi", "Email Koi", None),
        ("make a note to ring Mum\u2019s GP!", "ring Mum\u2019s GP!", None),
        ("add Mum\u2019s Card to my tasks please", "Mum\u2019s Card", None),
        (
            "add thank you cards to my shopping list!",
            "thank you cards",
            "shopping list",
        ),
        ("add AbC9? to my codes list, thanks", "AbC9?", "codes list"),
        ("add Vitamin D now to my Shopping list", "Vitamin D now", "shopping list"),
    ],
)
def test_what_is_noted_down_keeps_its_exact_words(text, title, list_name):
    command = match_quick_command(text)
    assert command is not None and command.tool == "quick_list_add"
    assert command.arguments.get("title") == title
    assert command.arguments.get("list") == list_name


@pytest.mark.parametrize(
    "text, words, when",
    [
        ("remind me to write thank you at 5pm", "write thank you", "at 5pm"),
        ("remind me at 5pm to write thank you", "write thank you", "at 5pm"),
        ("remind me at 5pm to call the bank now!", "call the bank now!", "at 5pm"),
        ("remind me to ask Dana why? at 5pm", "ask Dana why?", "at 5pm"),
        ("remind me to call Mum, at 5pm please", "call Mum", "at 5pm"),
        (
            "Remind me to use Sarah\u2019s code AbC9 at 5pm",
            "use Sarah\u2019s code AbC9",
            "at 5pm",
        ),
        ("remind me in 10 minutes to try Hunter2!", "try Hunter2!", "in 10 minutes"),
        ("remind me to move .env to Backup at 5pm", "move .env to Backup", "at 5pm"),
        ("remind me tomorrow to say Thanks at 5pm", "say Thanks", "tomorrow at 5pm"),
        ("todo: use code AbC9? at 5pm", "use code AbC9?", "at 5pm"),
        (
            "don\u2019t let me forget to ring Mum\u2019s GP at 5pm",
            "ring Mum\u2019s GP",
            "at 5pm",
        ),
        (
            "remind me to take Dad\u2019s Pills! every day at 9am",
            "take Dad\u2019s Pills!",
            "every day at 9am",
        ),
        (
            "remind me every day at 9am to say thank you",
            "say thank you",
            "every day at 9am",
        ),
        (
            "remind me to ring A, B and C every sunday at 11am, thanks",
            "ring A, B and C",
            "every sunday at 11am",
        ),
    ],
)
def test_a_reminder_keeps_its_exact_words(text, words, when):
    command = match_quick_command(text)
    assert command is not None and command.tool == "reminder_set"
    assert command.arguments == {"text": words, "when": when}


# Words that the tidying of a command takes off or changes, and marks it drops.
_EXACT_WORDS = [
    "write thank you",
    "call the bank now",
    "say Please",
    "use code AbC9?",
    "ring Sarah\u2019s GP!",
    "sign for me",
    "tell Koi thanks",
    "email Dr. Smith.",
    "open .env",
    "buy 2% milk",
    "go to B&Q (again)",
    "thank Jarvis",
    "PAY the Rent",
    "\u8cb7\u725b\u5976\uff01",
]
_SAID_TO_JARVIS = ["", " please", ", thanks!", ".", " thank you"]


@pytest.mark.parametrize(
    "form",
    [
        "note: {words}",
        "todo: {words}",
        "make a note to {words}",
        "add {words} to my shopping list{after}",
        "put {words} on my tasks{after}",
        "remind me at 5pm to {words}",
        "remind me to {words} at 5pm{after}",
        "todo: {words} at 5pm{after}",
        "remind me every day at 9am to {words}",
        "remind me to {words} every day at 9am{after}",
    ],
)
@pytest.mark.parametrize("before", ["", "Koi, ", "hey jarvis please "])
def test_no_word_or_mark_of_what_is_kept_is_changed(form, before):
    for words in _EXACT_WORDS:
        for after in _SAID_TO_JARVIS if "{after}" in form else [""]:
            text = before + form.format(words=words, after=after)
            command = match_quick_command(text)
            assert command is not None, text
            kept = command.arguments.get("title") or command.arguments.get("text")
            assert kept == words, text


@pytest.mark.parametrize("text", ["note: ?", "todo: ...", "note: \u2019", "todo:"])
def test_nothing_to_note_down_goes_to_the_model(text):
    assert match_quick_command(text) is None


@pytest.mark.parametrize(
    "text, stored",
    [
        ("note: the wifi password is Hunter2!", "the wifi password is Hunter2!"),
        ("note: password=Abc123?", "password=Abc123?"),
        ("todo: write thank you", "write thank you"),
        ("note: call the bank now", "call the bank now"),
        ("note: Sarah\u2019s locker code is AbC9", "Sarah\u2019s locker code is AbC9"),
    ],
)
def test_a_note_is_stored_as_it_was_written(tmp_path, text, stored):
    from zoneinfo import ZoneInfo

    from openjarvis.quick_lists.service import QuickLists
    from openjarvis.quick_lists.store import Repository
    from openjarvis.tools.quick_lists import QuickListAddTool

    repo = Repository.open(tmp_path / "ql.db")
    try:
        service = QuickLists(repo, ZoneInfo("Europe/London"))
        command = match_quick_command(text)
        result = QuickListAddTool(service).execute(**command.arguments)
        assert result.success and stored in result.content
        assert [entry.title for entry in repo.list_entries()] == [stored]
    finally:
        repo.close()


def test_a_reminder_is_stored_as_it_was_written(tmp_path):
    from openjarvis.reminders.store import ReminderStore
    from openjarvis.tools.reminders import ReminderSetTool

    store = ReminderStore(tmp_path / "reminders.db")
    command = match_quick_command(
        "Remind me in 10 minutes to give Sarah\u2019s code AbC9 to the bank now!"
    )
    result = ReminderSetTool(store).execute(**command.arguments)
    assert result.success
    assert [r.text for r in store.pending()] == [
        "give Sarah\u2019s code AbC9 to the bank now!"
    ]


@pytest.mark.parametrize(
    "text, title",
    [
        ("lyrics to Don\u2019t Stop Me Now", "don't stop me now"),
        ("show me the lyrics to thank you", "thank you"),
        ("lyrics to yellow please", "yellow"),
        ("lyrics to yellow, thanks", "yellow"),
        ("what are the lyrics to Right Now?", "right now"),
    ],
)
def test_a_song_title_keeps_its_last_words(text, title):
    command = match_quick_command(text)
    assert command is not None
    assert (command.tool, command.arguments) == (
        "lyrics",
        {"action": "find", "title": title},
    )


@pytest.mark.parametrize(
    "text",
    [
        "stop",
        "continue",
        "play some lofi",
        "play music",
        "set the volume to 130",
        "skip the intro of my essay",
        "what is overfitting",
        "who is this",
        "remind me to email every member at 5",
        "remind me to pay rent on Monday 30 February at 9am",
        "remind me to call mum next week at 5pm",
        "remind me to take my pills every day at 9am and 9pm",
        "remind me again what the homework was",
        "snooze my alarm",
        "what does snooze do",
        "what does this line mean",
        "lyrics are 20 seconds late",
        "write lyrics about rain",
        "give me lyrics for a song about rain",
        "lyrics for my new song",
        "find the lyrics to paper moon and explain them",
        "translate the lyrics to paper moon",
        "pause\nand then explain resolution",
        # A reminder without a time: the model asks for one.
        "remind me to buy milk",
        "reminder: buy milk",
        "don't let me forget to buy milk",
        # A time that may be part of the note, and a deadline.
        "note: the train leaves at 5pm",
        "todo: hand in the essay by friday",
        "add book a table for 24 December to my tasks",
        # Not something to note down as it stands.
        "note that this function returns null",
        "jot down some ideas for the essay",
        "note to editor: fix this",
        "todo list",
        "remember to use British spelling",
        "add it to my shopping list",
        "put that on my tasks",
        "add milk and eggs to my shopping list",
        "add this song to my play list",
        "add github.com to the start page",
    ],
)
def test_leaves_everything_else_to_the_model(text):
    assert match_quick_command(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "where the fk is the qr code",
        "Where is the QR code?",
        "where's the qr",
        "I can't see the QR code",
        "can't find the voice clip qr code",
        "i don't see the qr code",
        "where is the vc qr code",
    ],
)
def test_lost_qr_code_brings_voice_clip_to_the_front(text):
    command = match_quick_command(text)
    assert command is not None
    assert (command.tool, command.arguments) == ("start_voice_clip", {})


@pytest.mark.parametrize(
    "text",
    [
        "where can I make a qr code",
        "what is a qr code",
        "where is the qr code for my wifi",
        "scan the qr code",
        "qr code",
        "how do I read a qr code on my phone",
    ],
)
def test_other_qr_code_questions_go_to_the_model(text):
    assert match_quick_command(text) is None


class _Media(BaseTool):
    tool_id = "media_control"

    def __init__(self):
        self.calls = []

    @property
    def spec(self):
        return ToolSpec(
            name="media_control", description="media", parameters={"type": "object"}
        )

    def execute(self, **params):
        self.calls.append(params)
        return ToolResult(
            tool_name="media_control", content="Skipped to the next track: B."
        )


def test_orchestrator_runs_quick_command_without_the_model():
    reply_evidence.clear()
    engine = MagicMock()
    media = _Media()
    result = OrchestratorAgent(engine, "m", tools=[media]).run("next song")
    assert result.content == "Skipped to the next track: B."
    assert media.calls == [{"action": "next"}]
    engine.generate.assert_not_called()
    assert result.metadata["quick_command"] == "media_control"


def test_quick_command_needs_its_tool_enabled():
    engine = MagicMock()
    engine.generate.return_value = {"content": "Hello.", "tool_calls": []}
    OrchestratorAgent(engine, "m", tools=[_Media()]).run("vc")  # no start_voice_clip
    engine.generate.assert_called()


def test_quick_commands_can_be_switched_off():
    engine = MagicMock()
    engine.generate.return_value = {"content": "ok", "tool_calls": []}
    OrchestratorAgent(engine, "m", tools=[_Media()], quick_commands=False).run(
        "next song"
    )
    engine.generate.assert_called()


def test_earlier_tool_backed_reply_gets_its_tool_call_back():
    reply_evidence.clear()
    media = _Media()
    first = OrchestratorAgent(MagicMock(), "m", tools=[media]).run("next song")

    engine = MagicMock()
    engine.generate.return_value = {"content": "It was B.", "tool_calls": []}
    agent = OrchestratorAgent(engine, "m", tools=[media], quick_commands=False)
    ctx = AgentContext()
    ctx.conversation.add(Message(role=Role.USER, content="next song"))
    ctx.conversation.add(Message(role=Role.ASSISTANT, content=first.content))
    agent.run("what did you skip to?", context=ctx)

    sent = engine.generate.call_args.args[0]
    roles = [m.role for m in sent]
    tool_index = roles.index(Role.TOOL)
    assert sent[tool_index - 1].tool_calls[0].name == "media_control"
    assert sent[tool_index].content == "Skipped to the next track: B."
    assert sent[tool_index + 1].content == first.content


def test_unknown_history_is_left_alone():
    reply_evidence.clear()
    messages = [Message(role=Role.ASSISTANT, content="Hi there.")]
    assert reply_evidence.expand_history(messages) == messages


@pytest.mark.parametrize(
    "text",
    [
        "what does this line mean",
        "Jarvis, what does this line mean?",
        "what's the next line",
        "what did she just sing",
        "translate this verse",
        "what is he saying",
    ],
)
def test_lyrics_questions_fetch_the_line_first(text):
    command = match_lyrics_question(text)
    assert command is not None
    assert (command.tool, command.arguments) == ("lyrics", {"action": "current"})


@pytest.mark.parametrize(
    "text",
    [
        "what does this line of code mean: x = 1",
        "what does this line in the file do",
        "write lyrics about rain",
        "show the full lyrics",
        "hide lyrics",
        "who sings this",
        "explain the first line of my essay",
        "what does the next line of this poem mean",
    ],
)
def test_other_questions_are_not_lyrics_questions(text):
    assert match_lyrics_question(text) is None


class _Lyrics(BaseTool):
    tool_id = "lyrics"

    def __init__(self):
        self.calls = []

    @property
    def spec(self):
        return ToolSpec(
            name="lyrics", description="lyrics", parameters={"type": "object"}
        )

    def execute(self, **params):
        self.calls.append(params)
        return ToolResult(
            tool_name="lyrics", content='Line being sung now: "Is this just fantasy?"'
        )


def test_lyrics_question_reaches_the_model_with_the_line():
    reply_evidence.clear()
    lyrics = _Lyrics()
    engine = MagicMock()
    engine.generate.return_value = {
        "content": "It asks whether life is real.",
        "tool_calls": [],
    }
    agent = OrchestratorAgent(engine, "m", tools=[lyrics])
    result = agent.run("what does this line mean")

    assert lyrics.calls == [{"action": "current"}]
    sent = engine.generate.call_args.args[0]
    tool_msgs = [m for m in sent if m.role == Role.TOOL]
    assert tool_msgs and "Is this just fantasy?" in tool_msgs[0].content
    call_msg = sent[sent.index(tool_msgs[0]) - 1]
    assert call_msg.role == Role.ASSISTANT and call_msg.tool_calls[0].name == "lyrics"
    assert result.content == "It asks whether life is real."
    assert [r.tool_name for r in result.tool_results] == ["lyrics"]


def test_lyrics_question_without_the_tool_goes_straight_to_the_model():
    engine = MagicMock()
    engine.generate.return_value = {"content": "Which line?", "tool_calls": []}
    OrchestratorAgent(engine, "m", tools=[_Media()]).run("what does this line mean")
    sent = engine.generate.call_args.args[0]
    assert not [m for m in sent if m.role == Role.TOOL]


@pytest.mark.parametrize(
    "request_text, given, expected",
    [
        (
            "create a claude session, model opus with high effort to investigate",
            {"task": "t"},
            {"task": "t", "model": "opus", "effort": "high"},
        ),
        (
            "use sonnet at max effort",
            {"task": "t"},
            {"task": "t", "model": "sonnet", "effort": "max"},
        ),
        (
            "claude session with extra high effort",
            {"task": "t"},
            {"task": "t", "effort": "xhigh"},
        ),
        (
            "effort: low please, haiku",
            {"task": "t"},
            {"task": "t", "model": "haiku", "effort": "low"},
        ),
        (
            "model opus, high effort",
            {"task": "t", "model": "sonnet", "effort": "low"},
            {"task": "t", "model": "sonnet", "effort": "low"},
        ),
        ("compare opus and sonnet output", {"task": "t"}, {"task": "t"}),
        ("fix the high cpu bug", {"task": "t"}, {"task": "t"}),
    ],
)
def test_coding_session_gets_the_model_and_effort_the_user_named(
    request_text, given, expected
):
    filled = complete_arguments("start_coding_session", json.dumps(given), request_text)
    assert json.loads(filled) == expected


def test_other_tools_and_bad_arguments_are_left_alone():
    assert (
        complete_arguments("media_control", '{"a": 1}', "opus high effort")
        == '{"a": 1}'
    )
    assert complete_arguments("start_coding_session", "not json", "opus") == "not json"
    assert complete_arguments("open_on_pc", "not json", "打開論文資料夾") == "not json"
    assert complete_arguments("start_coding_session", "[1]", "opus") == "[1]"


class _Coding(BaseTool):
    tool_id = "start_coding_session"

    def __init__(self):
        self.calls = []

    @property
    def spec(self):
        return ToolSpec(
            name="start_coding_session",
            description="coding",
            parameters={"type": "object"},
        )

    def execute(self, **params):
        self.calls.append(params)
        return ToolResult(tool_name="start_coding_session", content="Started.")


def test_orchestrator_fills_the_named_model_into_the_tool_call():
    reply_evidence.clear()
    coding = _Coding()
    engine = MagicMock()
    engine.generate.side_effect = [
        {
            "content": "",
            "tool_calls": [
                {
                    "id": "c1",
                    "name": "start_coding_session",
                    "arguments": json.dumps({"task": "look into it"}),
                }
            ],
        },
        {"content": "Started a session.", "tool_calls": []},
    ]
    OrchestratorAgent(engine, "m", tools=[coding]).run(
        "start a claude session with opus on high effort to look into it"
    )
    assert coding.calls == [{"task": "look into it", "model": "opus", "effort": "high"}]


@pytest.mark.parametrize(
    ("request_text", "given", "target"),
    [
        ("幫我打開論文大綱個資料夾", "thesis outline folder", "論文大綱"),
        ("幫我打開論文大綱個資料夾", "論文大綱", "論文大綱"),
        # An app or a site has a name in both languages.
        ("打開油管", "youtube", "youtube"),
        ("open the thesis folder", "thesis folder", "thesis folder"),
    ],
)
def test_a_translated_folder_name_is_put_back(request_text, given, target):
    arguments = json.dumps({"target": given}, ensure_ascii=False)
    filled = complete_arguments("open_on_pc", arguments, request_text)
    assert json.loads(filled)["target"].startswith(target)
