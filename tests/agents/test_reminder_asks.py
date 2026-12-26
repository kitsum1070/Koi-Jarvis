"""Which messages ask for a new reminder, and when one is still owed."""

from __future__ import annotations

import json
from datetime import datetime

import pytest

from openjarvis.agents import reminder_asks, tool_requests
from openjarvis.core.types import Message, Role, ToolResult

# A reply with nothing behind it. What it says plays no part, unless it asks.
REPLY = "好，我會在 20:30 通知你。"
# What the agent adds to the newest message before the model reads it.
CLOCK = "\n\n(Now: Wednesday 23 December 2026, 14:05, UTC+00:00)"

ASKS = [
    "At 5pm remind me to call mum",
    "唔好唔記得八點提我食藥",
    "八點半提我熄爐",
    "二十分鐘後提我熄爐",
    "20分鐘之後提提我",
    "聽日朝早九點提我開會",
    "你可唔可以喺 20:30 提我睇波",
    "記得八點提我食藥",
    "明天下午三點提醒我開會",
    "可以八點提醒我嗎？",
    "請在20:30通知我",
    "幫我設個提醒，八點半覆電話",
    "七點叫我起身",
    "我煲緊湯。八點半提我熄爐呀",
    "半個鐘後提醒我收衫",
    "Can you remind me in 20 minutes to turn off the stove?",
    "please remind me at 8:30pm to call back",
    "Set a reminder for 5pm to call mum",
    "The soup is on. Could you remind me at 8:30pm to switch it off?",
    "Don't forget to remind me at 5pm to call mum",
    "I need a reminder at 6:15 for the bins",
    "Thanks! Now remind me at 17:45 to leave",
    "remind me about the dentist at 3pm",
    "Will you remind me at 5pm to call mum?",
    "八點半提我熄爐。唔該晒",
    "great, remind me at 5pm then",
    # A second part that takes nothing back.
    "八點半提我熄爐，唔好唔記得",
    "五點提我，等陣要出去",
    "聽日九點提我交功課，不可以遲",
    "remind me at 8 to take my pills, I can't miss them",
    "remind me at 5pm to call mum, don't let me forget",
    "remind me at 5 to call mum, not dad",
    "remind me in 10 minutes, the pasta can't overcook",
    "remind me at 11pm to go to bed, no excuses",
    "五點提我打電話畀阿媽，唔好遲",
    "半個鐘後提我收衫，唔係會落雨",
    "晚上十點提醒我睡覺，別太晚",
    "晏晝兩點提我開會",
    # Another sentence that is about a call or a mail, not about a text.
    "我要打電話畀阿媽。五點提我",
    "I need to email Sam. Remind me at 5pm.",
    "Got a message from mum. Remind me at 6 to call her back.",
    "八點半提我熄爐，唔該",
    "八點半提我好唔好",
    "Remind me at 5 to call mum, thanks",
]

ASKS_FOR_NOTHING_NEW = [
    # About a reminder there is, with no time of its own.
    "please don't forget to remind me",
    "記得提我呀",
    "你記得提我呀，唔好唔記得",
    # Cancelling and changing.
    "cancel my 5pm dentist reminder",
    "取消八點半嘅提醒",
    "delete the reminder for 20:30",
    "move my 5pm reminder to 6pm",
    "將八點嘅提醒改做九點",
    "snooze it until 5pm",
    "remind me at 5pm? no, cancel that",
    "don't remind me at 5pm",
    "no need to remind me at 5pm any more",
    "唔使八點提我啦",
    "八點唔好提我",
    "不用在八點提醒我了",
    # Questions and complaints.
    "what reminders do I have?",
    "我有咩提醒？",
    "did you remind me at 5pm?",
    "Why didn't you remind me at 5pm?",
    "I asked you to remind me at 5pm and you didn't",
    "我叫你八點提我，你冇提",
    "頭先你話八點提我",
    "你提咗我未？",
    "how do I set a reminder for 5pm?",
    "how do reminders work?",
    # Someone else reminds, tells or calls.
    "老師提醒我八點要交功課",
    "老闆叫我八點開會",
    "公司通知我九點返工",
    "my boss will remind me at 5pm anyway",
    "He said he'd remind me at 5pm",
    "The bank will notify me at 9:00 about the transfer",
    "my mum says remind me at 5pm",
    "I told you, remind me at 5pm!",
    "媽咪話八點提我",
    # Words for someone else.
    "the letter says: remind me at 5pm",
    "write a text to John: remind me at 5pm to bring the keys",
    "寫封信俾John，八點提我帶鎖匙",
    'translate "remind me at 5pm" into French',
    "叫阿媽八點提我",
    # "Remind me" that asks for words.
    "八點提我定九點提我好？",
    "remind me what's on at 5pm",
    "remind me who is coming at 8:30",
    "提我一下八點有咩節目",
    "提醒我一下明天九點有什麼安排",
    # Other everyday requests.
    "add the lab report to my uni list for thursday",
    "summarise this letter from the bank",
    "when do the doors open?",
    "what's on my list for 5pm?",
    "play some music at 20:30 volume",
    "The alarm rang at 5pm",
    "yes",
    "好",
    "yes, add it",
    "",
    "remind me at what time the 5pm meeting ends",
    # Text that was pasted to be worked on, not said to Jarvis.
    "Translate this into Chinese:\nremind me at 5pm to call mum",
    "Summarise this email:\nHi Alex,\nPlease remind me at 3pm tomorrow to send "
    "the contract.\nSam",
    "Fix the grammar:\nRemind me at 5pm for call mum",
    "將呢句翻譯成英文\n八點半提我熄爐",
    'He wrote: "Hi. Remind me at 5pm to call." What should I answer',
    "Sam's message: Hi. Please remind me at 3pm to send the contract. Thanks",
    "Here is my note. Remind me at 5pm to call mum. Make it sound formal.",
    "Remind me at 5pm to call mum. Translate that into Chinese.",
    "幫我改下呢句。八點半提我熄爐。",
    # More ways to hand over a text, or to quote one.
    "幫我譯做英文，八點半提我熄爐",
    "佢講，八點半提我",
    "點樣講。八點半提我熄爐",
    "How would you say this in Cantonese. Remind me at 5pm to call mum",
    "我寫咗封信。八點半提我熄爐",
    "幫我總結下。八點半提我熄爐",
    "佢傳咗訊息嚟，八點半提我",
    "八點半別提我",
    "別八點半提我",
    # Taken back in the same message.
    "remind me at 5pm to call mum. actually no, don't bother",
    "remind me at 5pm to call mum. no wait, ignore that",
    "remind me at 5pm to call mum. leave it",
    "remind me at 5pm to call mum. Undo that.",
    "五點提我打電話。唔使喇",
    "五點提我打電話。算啦",
    "五點提我打電話。不用啦",
    "八點提我食藥。等等，唔好",
    "remind me at 5pm to call mum, actually don't",
    "remind me at 5pm - no, 6pm",
    "五點提我，唔使啦",
    "五點提我打電話…都係唔洗",
    "remind me at 5, sorry, 6",
    "八點提我食藥，唔係，九點",
    # Someone else is to be reminded, and a question about the past.
    "八點半提我老婆食藥",
    "八點半叫我個仔起身",
    "八點半提我未呀？",
    # "The 8:30 one."
    "八點半提我嗰個唔要",
    "八點半提我嗰個改九點",
    # A day without a time of day: the model may rightly ask for one.
    "remind me tomorrow to call mum",
    "聽日提我交功課",
    # The time stands in another sentence.
    "Remind me to call mum. Also, what's on at 5pm?",
]


@pytest.mark.parametrize("note", ["", CLOCK])
@pytest.mark.parametrize("message", ASKS)
def test_a_message_that_asks_for_a_new_reminder(message: str, note: str) -> None:
    assert reminder_asks.owed(message + note, REPLY, [], [])


@pytest.mark.parametrize("note", ["", CLOCK])
@pytest.mark.parametrize("message", ASKS_FOR_NOTHING_NEW)
def test_a_message_that_asks_for_no_new_reminder(message: str, note: str) -> None:
    assert not reminder_asks.owed(message + note, REPLY, [], [])


def test_a_call_that_would_be_held_after_reading_is_not_asked_for(monkeypatch) -> None:
    # The model is only told to call the tool where the call would then run
    # straight away, also with a page or a file in the chat.
    message = "At 5pm remind me to call mum"
    assert reminder_asks.owed(message, REPLY, [], [])
    monkeypatch.setattr(tool_requests, "asks_for", lambda *_: False)
    assert not reminder_asks.owed(message, REPLY, [], [])


def _chat(*turns: str) -> list[Message]:
    roles = (Role.USER, Role.ASSISTANT)
    return [Message(role=roles[n % 2], content=text) for n, text in enumerate(turns)]


@pytest.mark.parametrize(
    "earlier, message",
    [
        # The reminder is there, and the user speaks of it with its time.
        (
            ["remind me at 5pm to call mum", "Reminder set for 17:00: call mum."],
            "Don't forget to remind me at 5pm to call mum",
        ),
        (["八點半提我熄爐", "好，20:30 提你熄爐。"], "你記得八點半提我呀"),
        (["八點半提我熄爐", "好，20:30 提你熄爐。"], "記得 8:30pm 提我熄爐"),
        # One that was cancelled must never come back by itself.
        (
            ["cancel my 5pm dentist reminder", "Done, the 5pm reminder is cancelled."],
            "please remind me at 5pm to ring the dentist",
        ),
    ],
)
def test_a_time_jarvis_has_named_before_is_left_alone(earlier, message) -> None:
    chat = _chat(*earlier)
    assert not reminder_asks.owed(message, REPLY, [], chat)


@pytest.mark.parametrize(
    "earlier, message",
    [
        # Another time is another reminder.
        (["八點半提我熄爐", "好，20:30 提你熄爐。"], "九點再提我一次"),
        # An offer has set nothing, and neither has a reply that was corrected.
        (["我煲緊湯", "要唔要我 20:30 提你？"], "好，20:30 提我"),
        (
            [
                "八點半提我熄爐",
                f"好，我會在 20:30 通知你。\n\n{reminder_asks.NOTES[1]}",
            ],
            "八點半提我熄爐",
        ),
        # "In 20 minutes" is a new time whenever it is said.
        (["二十分鐘後提我熄爐", "好，20 分鐘後提你。"], "二十分鐘後提我熄爐"),
        # A time that only the user has said is not one Jarvis has named.
        (["it is 14:05 now", "Yes."], "Can you remind me at 14:05 to ring the bank?"),
    ],
)
def test_a_time_that_is_new_to_the_chat_is_owed(earlier, message) -> None:
    chat = _chat(*earlier)
    assert reminder_asks.owed(message, REPLY, [], chat)


@pytest.mark.parametrize(
    "earlier, message",
    [
        (
            ["二十分鐘後提我熄爐", "Reminder set for 14:25: 熄爐"],
            "記得二十分鐘後提我呀",
        ),
        (
            ["remind me in 3 hours to call mum", "Reminder set for 17:05: call mum."],
            "thanks, don't forget to remind me in 3 hours",
        ),
        (["八點半提我熄爐", "好，20:30 提你熄爐。"], "記得九點提我食藥"),
    ],
)
def test_do_not_forget_is_about_a_reminder_that_is_there(earlier, message) -> None:
    # Once Jarvis has named a time, "remember to" may mean that reminder,
    # whatever time the message gives.
    chat = _chat(*earlier)
    assert not reminder_asks.owed(message, REPLY, [], chat)
    assert reminder_asks.owed(message, REPLY, [], [])


@pytest.mark.parametrize(
    "message",
    [
        "六點提我記得帶鎖匙",
        "remind me at 9pm so I don't forget my passport",
        "remind me at 8 to remember to take the bins out",
        "八點半提我熄爐，唔好唔記得",
    ],
)
def test_remember_after_the_asking_words_is_part_of_the_task(message: str) -> None:
    chat = _chat("when does the library close", "It closes at 22:00 today.")
    assert reminder_asks.owed(message, REPLY, [], chat)


@pytest.mark.parametrize(
    "message, asks",
    [
        ("wake me at 7:15 tomorrow", True),
        ("Can you wake me up at 7:15 tomorrow please", True),
        ("wake me up in 20 minutes", True),
        ("tell Sam to wake me up at 7:15", False),
        ("my alarm didn't wake me up at 7:15", False),
    ],
)
def test_wake_me_asks_for_a_reminder(message: str, asks: bool) -> None:
    assert reminder_asks.owed(message, "OK, I will wake you.", [], []) is asks


def test_a_reminder_tool_that_ran_earlier_names_its_time() -> None:
    chat = [
        Message(role=Role.USER, content="八點半提我熄爐"),
        Message(
            role=Role.TOOL,
            content="Reminder #1 set for 20:30: 熄爐",
            name="reminder_set",
        ),
        Message(role=Role.ASSISTANT, content="好。"),
    ]
    assert not reminder_asks.owed("你記得八點半提我呀", REPLY, [], chat)


ASK = "八點半提我熄爐"


def _result(name: str, success: bool = True, **metadata) -> ToolResult:
    return ToolResult(tool_name=name, content="", success=success, metadata=metadata)


@pytest.mark.parametrize(
    "result",
    [
        _result("reminder_set"),
        _result("reminder_list"),
        _result("reminder_cancel"),
        # The tool refused, and the model has read why.
        _result("reminder_set", success=False),
    ],
)
def test_nothing_is_owed_once_a_reminder_tool_ran(result: ToolResult) -> None:
    assert not reminder_asks.owed(ASK, REPLY, [result], [])


def test_another_tool_does_not_set_the_reminder() -> None:
    assert reminder_asks.owed(ASK, REPLY, [_result("quick_list_add")], [])
    assert reminder_asks.owed(ASK, REPLY, [_result("think"), _result("web_search")], [])


def test_a_held_reminder_counts_only_when_the_reply_asks_about_it() -> None:
    held = _result("reminder_set", success=False, unasked=True, ask="Shall I set it?")
    other = _result("quick_list_add", success=False, unasked=True, ask="Shall I add?")
    # A yes to the question sets it.
    assert not reminder_asks.owed(ASK, REPLY, [held], [], waiting=held)
    # The reply asks about the other call, so no yes will set this one.
    assert reminder_asks.owed(ASK, REPLY, [other, held], [], waiting=other)
    assert reminder_asks.owed(ASK, REPLY, [held], [])


def test_the_line_that_none_is_set() -> None:
    english = reminder_asks.told("I'll remind you at 8:30pm.", "remind me at 8:30pm")
    assert english == (
        "I'll remind you at 8:30pm.\n\n(Correction: no reminder was set, so "
        "nothing will notify you. Please ask once more.)"
    )
    chinese = reminder_asks.told("好，我會在 20:30 通知你。", ASK)
    assert chinese.endswith("（更正：沒有設定提醒，所以到時不會有通知。請再說一次。）")
    # Said once.
    assert reminder_asks.told(chinese, ASK) == chinese


@pytest.mark.parametrize(
    "reply",
    [
        "上午定下午？",
        "Morning or evening?",
        "你想提你做咩？話我知。",
        "That time has passed today. Do you mean tomorrow?",
    ],
)
def test_a_reply_that_asks_the_user_something_is_left_alone(reply: str) -> None:
    assert not reminder_asks.owed("八點提我食藥", reply, [], [])
    assert reminder_asks.owed("八點提我食藥", "好的，沒問題！", [], [])


@pytest.mark.parametrize(
    "asked, when",
    [
        (ASK, "8.30pm"),
        (ASK, "8:30pm"),
        (ASK, "20:30"),
        (ASK, "today at 8:30"),
        ("聽日朝早七點四十五提我出門", "tomorrow at 7:45am"),
        ("二十分鐘後提我熄爐", "in 20 minutes"),
        ("半個鐘後提醒我收衫", "in 30 minutes"),
        ("半個鐘後提醒我收衫", "in half an hour"),
        ("一個鐘後提我", "in 60 minutes"),
        ("Could you remind me at 5 to call mum?", "5"),
        # Not a time that is read here: the tool says what it makes of it.
        (ASK, "tonight"),
        (ASK, ""),
    ],
)
def test_the_users_own_time_passes(asked: str, when: str) -> None:
    arguments = json.dumps({"text": "x", "when": when})
    assert reminder_asks.other_time(asked, arguments) is None


@pytest.mark.parametrize(
    "asked, when",
    [
        # What the real model wrote when it was asked once more.
        (ASK, "18:30"),
        ("九點提我打電話俾阿媽", "14:05"),
        (ASK, "8:00"),
        ("二十分鐘後提我熄爐", "in 30 minutes"),
        ("二十分鐘後提我熄爐", "14:25"),
    ],
)
def test_another_time_is_refused(asked: str, when: str) -> None:
    arguments = json.dumps({"text": "x", "when": when})
    refused = reminder_asks.other_time(asked, arguments)
    assert refused is not None and not refused.success
    assert refused.content == reminder_asks.OTHER_TIME
    # A call that was refused has set nothing.
    assert reminder_asks.owed(asked, REPLY, [refused], [])


def test_settings_that_cannot_be_read_are_left_to_the_tool() -> None:
    assert reminder_asks.other_time(ASK, "not json") is None
    assert reminder_asks.other_time(ASK, "[]") is None
    assert reminder_asks.other_time(ASK, json.dumps({"when": 830})) is None


class _Tool:
    def __init__(self, name: str) -> None:
        self.spec = type("Spec", (), {"name": name})()


def test_only_an_agent_with_the_tool_can_set_one() -> None:
    assert reminder_asks.can_set([_Tool("quick_list_add"), _Tool("reminder_set")])
    assert not reminder_asks.can_set([_Tool("quick_list_add")])
    assert not reminder_asks.can_set([])


AFTERNOON = datetime(2026, 12, 23, 14, 5).astimezone()


@pytest.mark.parametrize(
    ("asked", "wrong", "right"),
    [
        ("聽晚八點提我打俾阿媽", "23 December at 20:00", "tomorrow 8pm"),
        ("聽晚八點提我打俾阿媽", "8pm", "2026-12-24 20:00"),
        ("聽晚八點提我打俾阿媽", "tomorrow at 8am", "24 December at 20:00"),
        ("後日朝早九點提我交功課", "tomorrow 9am", "2026-12-25 09:00"),
        ("今晚八點提我食藥", "tomorrow 8pm", "8pm"),
        ("明天早上七点叫醒我", "7pm", "tomorrow at 7"),
        ("下晝三點提我", "3am", "15:00"),
        ("大後日十點提我食藥", "tomorrow 10am", "26 December at 10:00"),
        ("大後天晚上八點提我食藥", "25 December at 8pm", "in 3 days at 8pm"),
        ("後晚十點提我食藥", "tomorrow 10pm", "25 December at 22:00"),
        ("明朝八點提我食藥", "today 8pm", "tomorrow 8am"),
        ("後朝八點提我食藥", "tomorrow 8am", "25 December at 08:00"),
    ],
)
def test_a_day_or_half_a_day_off_what_was_said_in_chinese(asked, wrong, right):
    def refused(when: str):
        call = json.dumps({"text": "x", "when": when})
        return reminder_asks.wrong_time(asked, call, [], AFTERNOON)

    assert refused(wrong) is not None and refused(right) is None


@pytest.mark.parametrize(
    ("asked", "when"),
    [
        ("今晚八點提我聽日帶遮", "tomorrow 8pm"),
        ("八點提我聽日考試", "tomorrow 8am"),
        ("聽日八點開會，提我", "today 8pm"),
        ("聽晚八點飛機，前兩個鐘提我", "tomorrow 6pm"),
        ("今晚十二點提我瞓覺", "2026-12-24 00:00"),
        ("每晚八點提我食藥", "every day at 8pm"),
        ("星期五九點提我", "25 December 9am"),
        ("三日後晚八點提我食藥", "26 December at 20:00"),
        ("放工後晚上八點提我食藥", "today 8pm"),
        ("考試後晚八點提我瞓覺", "tomorrow 8pm"),
    ],
)
def test_a_day_that_may_be_about_something_else_is_left_alone(asked, when):
    call = json.dumps({"text": "x", "when": when})
    assert reminder_asks.wrong_time(asked, call, [], AFTERNOON) is None


def test_just_after_midnight_tonight_can_be_either_day():
    now = AFTERNOON.replace(day=24, hour=0)
    for when in ("today 8pm", "tomorrow 8pm"):
        call = json.dumps({"text": "x", "when": when})
        assert reminder_asks.wrong_time("聽晚八點提我", call, [], now) is None
