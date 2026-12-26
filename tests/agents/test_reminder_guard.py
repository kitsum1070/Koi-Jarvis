"""No reminder at a time the user did not say, from a text, or for a second time."""

from __future__ import annotations

import json
from datetime import datetime

import pytest

from openjarvis.agents import reminder_asks
from openjarvis.core.types import Message, Role

ASK = "八點半提我熄爐"
AFTERNOON = datetime(2026, 12, 23, 14, 5)
MORNING = datetime(2026, 12, 23, 7, 0)
NIGHT = datetime(2026, 12, 23, 22, 0)


def _chat(*turns: str) -> list[Message]:
    roles = (Role.USER, Role.ASSISTANT)
    return [Message(role=roles[n % 2], content=text) for n, text in enumerate(turns)]


def _refused(message, when, text="熄爐", now=AFTERNOON, earlier=(), **more):
    arguments = json.dumps({"text": text, "when": when, **more})
    result = reminder_asks.wrong_time(message, arguments, _chat(*earlier), now)
    return "" if result is None else result.content


# ----------------------------------------------------------------------------
# The time
# ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "message, when, right",
    [
        # What the real model wrote for half hours.
        (ASK, "18:30", "8:30pm"),
        ("七點半提我開會", "17:30", "7:30pm"),
        ("九點半提我收衫", "17:30", "9:30pm"),
        ("麻煩你八點半提我熄爐，唔該", "18:30", "8:30pm"),
        ("八點三十分提我熄爐", "18:30", "8:30pm"),
        ("八點半提我熄爐", "六點半", "8:30pm"),
        ("八點半叫醒我", "18:30", "8:30am, unless they mean a nap"),
        (ASK, "14:05", "8:30pm"),
        (ASK, "8:00pm", "8:30pm"),
        # The tool has a time of its own for these.
        (ASK, "tonight", "8:30pm"),
        (ASK, "in 6 hours", "8:30pm"),
        (ASK, "every day at 18:30", "8:30pm"),
        # A day or a part of the day is the user's to name.
        ("今晚八點半提我熄爐", "18:30", "8:30"),
        ("聽日八點半提我熄爐", "tomorrow at 18:30", "8:30"),
        ("星期五三點半提我熄爐", "friday at 5:30pm", "3:30"),
        ("remind me at 5pm to call mum", "6pm", "5:00pm"),
        ("remind me at 5pm to call mum", "5am", "5:00pm"),
        ("remind me at 17:00 to call mum", "5am", "5:00pm"),
        ("remind me at 5:30 pm to call mum", "5:30am", "5:30pm"),
        ("At 5:30 remind me to call mum", "6:30pm", "5:30pm"),
        ("can you wake me up at 7:15 tomorrow", "tomorrow at 6:15am", "7:15"),
        # What to do stands between the time and the words that ask.
        ("八點半熄爐，提我", "18:30", "8:30pm"),
        ("八點半要熄爐, 唔該提我", "18:30", "8:30pm"),
        ("今晚八點半熄爐，提我，唔該", "18:30", "8:30"),
        # No space before the digit.
        ("聽日3pm提我打俾阿媽", "tomorrow at 5pm", "3:00pm"),
        ("聽朝七點一刻叫醒我", "tomorrow at 7:06am", "7:15"),
        ("今晚七點三刻提我出門口", "today at 7:30pm", "7:45"),
        # 十二點 on a Tuesday, not 二十二點.
        ("星期二十二點提我食飯", "tuesday at 10pm", "12:00"),
    ],
)
def test_a_time_that_contradicts_the_message_is_refused(message, when, right) -> None:
    refused = _refused(message, when)
    assert f"The user asked for {right}." in refused


@pytest.mark.parametrize(
    "when",
    [
        "20:30",
        "8:30pm",
        "8:30",
        "tonight at 8:30",
        "half past 8",
        "in 6 hours and 25 minutes",
        # The user may mean the morning without saying so.
        "tomorrow at 8:30am",
        "八點半",
        "今晚八點半",
        # The tool says what is wrong with these.
        "五六點",
        "",
        None,
    ],
)
def test_the_users_own_time_is_left_alone(when) -> None:
    assert not _refused(ASK, when)


@pytest.mark.parametrize(
    "message, when",
    [
        ("星期二十二點提我食飯", "tuesday at 12pm"),
        ("星期二十點提我食藥", "tuesday at 10am"),
        ("星期二十一點提我食藥", "tuesday at 11am"),
        ("逢星期一至五十點提我食藥", "every weekday at 10am"),
        ("聽日3pm提我打俾阿媽", "tomorrow at 3pm"),
        # A meeting, and the model picks a time shortly before it.
        ("八點半熄爐，提我", "20:30"),
        ("八點半開會，提我", "20:15"),
        ("八點半開會，提我", "19:30"),
        ("八點半開會，提我", "19:00"),
        ("聽日八點考試，提我", "tonight at 9pm"),
        # What to do comes after the words that ask, so the time is the flight's.
        ("八點飛機，提我出門", "18:00"),
        ("八點飛機，提我出門", "17:00"),
        ("八點食飯，提我買餸", "18:00"),
        ("九點考試，提我", "18:00"),
    ],
)
def test_the_right_time_is_not_refused(message, when) -> None:
    assert not _refused(message, when)


def test_ten_to_7_is_held_to_10_minutes_before_7() -> None:
    assert "asked for 5:50pm." in _refused("remind me 10 to 6", "18:00")
    # The next one to come is in the evening, and nobody wakes up then.
    assert "asked for 6:50am, unless" in _refused("Wake me at ten to 7", "6:30am")


def test_the_refusal_names_the_next_one_to_come() -> None:
    assert "asked for 8:30pm." in _refused(ASK, "18:30", now=AFTERNOON)
    assert "asked for 8:30am." in _refused(ASK, "18:30", now=MORNING)
    assert "asked for 8:30am." in _refused(ASK, "18:30", now=NIGHT)


@pytest.mark.parametrize(
    "message, when",
    [
        # Five in the evening, and a morning that is not said.
        ("今晚五點提我熄爐", "5pm"),
        ("tonight at 5 remind me to leave", "17:00"),
        ("七點叫醒我", "tomorrow at 7am"),
        ("wake me up at 7", "tomorrow at 7am"),
        ("remind me on Boxing Day at 10 to call mum", "26 december at 10am"),
        # Two reminders, or two times.
        ("五點提我熄爐，聽朝提我買奶", "tomorrow at 9am"),
        ("五點提我熄爐，放工提我買奶", "6pm"),
        ("八點半提我熄爐，九點提我食藥", "21:00"),
        ("remind me at 5 and 6 to stretch", "6pm"),
        ("remind me at 5, 6 and 7 to stretch", "7pm"),
        ("五、六點提我熄爐", "5pm"),
        ("五六點提我熄爐", "5pm"),
        ("remind me at 5pm to call mum and tomorrow morning to buy milk", "tomorrow"),
        ("remind me at 5pm to call mum. At 6pm, to buy milk", "6pm"),
        ("remind me at 5pm to call mum and at six to call dad", "6pm"),
        ("remind me at 5pm to call mum and in a bit to check the oven", "3pm"),
        # A time that is worked out from another.
        ("remind me at 10 past 5 to call mum", "5:10pm"),
        ("remind me at 10 to 6 to call mum", "5:50pm"),
        ("remind me 10 to 6 to call mum", "17:50"),
        ("wake me at ten to seven", "tomorrow at 6:50am"),
        ("remind me half an hour before my 5pm call", "4:30pm"),
        ("remind me about my 5pm call", "4:45pm"),
        ("remind me to leave for the 9:15 train", "8:45pm"),
        ("remind me by 5pm to send the form", "4:30pm"),
        ("remind me at 5pm Hong Kong time to call mum", "9am"),
        ("remind me at 5pm in London", "9am"),
        ("五點有堂，提我早啲出門口", "4:30pm"),
        ("八點開會，提我早十分鐘", "19:50"),
        ("八點前提我熄爐", "19:45"),
        ("八點嘅會提我", "19:45"),
        ("提我五點去接阿仔", "4:45pm"),
        ("五點提我熄爐，等陣，遲半個鐘", "5:30pm"),
        # In Cantonese these are a quarter past.
        ("三點三提我熄爐", "15:15"),
        ("八點一刻提我熄爐", "20:15"),
        ("八點三個字提我熄爐", "20:15"),
        # No time of day in the message, or no new reminder.
        ("remind me to call mum", "6pm"),
        ("二十分鐘後提我熄爐", "14:25"),
        ("make it 9 instead", "21:00"),
        ("改做九點", "21:00"),
        ("yes", "20:30"),
    ],
)
def test_another_time_may_be_right(message, when) -> None:
    assert not _refused(message, when)


def test_a_time_agreed_on_before_is_right_for_that_reminder_only() -> None:
    earlier = ("the stove is on", "Shall I remind you at 8:30pm to turn off the stove?")
    both = "yes, and remind me at 5pm to call mum"
    assert reminder_asks._said_time(both) is not None
    assert not _refused(both, "8:30pm", "turn off the stove", earlier=earlier)
    assert _refused(both, "8:30pm", "call mum", earlier=earlier)
    # The wrong time was said before, and the user puts it right.
    assert _refused("唔係，八點半提我熄爐", "18:30", earlier=(ASK, "好，18:30 提你。"))


def test_a_snooze_and_settings_that_cannot_be_read_are_left_to_the_tool() -> None:
    assert not _refused(ASK, "18:30", snooze=True)
    for arguments in ("not json", "[]", ""):
        assert reminder_asks.wrong_time(ASK, arguments, [], AFTERNOON) is None


# ----------------------------------------------------------------------------
# A text to work on
# ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "translate into English: 八點半提我熄爐",
        "Fix the grammar: remind me at 5pm to call the bank and pays rent",
        "Translate this into Chinese:\nremind me at 5pm to call mum",
        "please translate: remind me at 5pm to call mum",
        "Rewrite this more politely: remind me at 5pm",
        "can you make this sound formal: remind me at 5pm",
        '"remind me at 5pm to call mum" translate to Chinese',
        "How do you say remind me at 5pm in Chinese?",
        "what does 八點半提我熄爐 mean",
        "翻譯「八點半提我熄爐」",
        "「八點半提我熄爐」譯做英文",
        "將呢句譯做英文：八點半提我熄爐",
        "幫我改下文法：八點半提我熄爐",
        "英文點講：八點半提我熄爐",
        "把這句翻譯成英文：八點半提我關爐",
    ],
)
def test_a_text_to_work_on_sets_nothing(message: str) -> None:
    refused = reminder_asks.from_a_text(message, "reminder_set")
    assert refused is not None and not refused.success
    assert refused.metadata == {"unasked": True}


@pytest.mark.parametrize(
    "message",
    [
        ASK,
        "set a reminder for 5pm: call mum",
        "提我五點：打電話",
        "Note: remind me at 5pm to call mum",
        "grammar: remind me at 5pm to do my homework",
        "fix the bike: remind me at 5pm",
        "Correct, remind me at 5pm to call mum",
        "translate this and remind me at 5pm to send it",
        "Translate this: thank you, and remind me at 5pm to send it",
        "Translate: good morning. Then remind me at 5pm to send it",
        "Translate chapter 3: remind me tomorrow at 9",
        "Translate this\nremind me at 5pm to call mum",
        "how do you say thank you in Japanese, and remind me at 5pm to call mum",
        "what does OBE mean, and remind me at 5pm to call mum",
        "多謝嘅日文點講，八點提我打俾阿媽",
        "summarise this file, remind me at 5pm to reply",
        "spelling test tomorrow, remind me at 5pm to revise",
        "譯咗呢句同埋八點提我交功課",
        "譯完，八點提我交",
        "I have to translate chapter 3, remind me at 5pm",
        "remind me at 5pm to fix the grammar in my essay",
        "八點半提我改功課",
        "yes",
    ],
)
def test_a_message_that_may_ask_for_a_reminder_is_left_alone(message: str) -> None:
    assert reminder_asks.from_a_text(message, "reminder_set") is None


def test_no_list_entry_is_made_of_the_reminder_instead() -> None:
    # The real model did that when the reminder was refused.
    message = "translate into English: 八點半提我熄爐"
    assert reminder_asks.from_a_text(message, "quick_list_add") is not None
    assert reminder_asks.from_a_text(message, "web_search") is None
    # This entry has nothing to do with a reminder.
    message = "Translate: good morning. Then add it to my list"
    assert reminder_asks.from_a_text(message, "quick_list_add") is None


def test_a_long_message_is_read_quickly() -> None:
    # Each of these took minutes with patterns that can match in many ways.
    for message in (
        f"translate {'into' * 40}x: remind me at 5pm",
        f"{'1' * 200} translate this, remind me at 5pm",
        "translate this " * 5000 + "\nremind me at 5pm",
    ):
        reminder_asks.from_a_text(message, "reminder_set")
        reminder_asks.wrong_time(message, '{"when": "6pm"}', [], AFTERNOON)


# ----------------------------------------------------------------------------
# A reminder that is there already
# ----------------------------------------------------------------------------

TOOL_SAID = (
    "Reminder #1 set for 14:25 today (Wed 23 Dec): 熄爐. A Windows notification will "
    "pop up at that time."
)


def _set_before(*after: str) -> list[Message]:
    asked, reply = _chat("20 分鐘後提我熄爐", "好，14:25 提你熄爐。")
    ran = Message(role=Role.TOOL, content=TOOL_SAID, name="reminder_set")
    return [asked, ran, reply, *_chat(*after)]


@pytest.mark.parametrize(
    "message",
    [
        # The real model set a second one for this, two minutes later.
        "别忘了提醒我",
        "別忘了提醒我",
        "別忘記提醒我呀",
        "記得提我呀",
        "唔好唔記得提我",
        "好，記得提醒我",
        "記得二十分鐘後提我呀",
        "don't forget to remind me",
        "Don't forget to remind me about it, thanks",
        "remember to remind me at 14:25",
    ],
)
def test_do_not_forget_sets_no_second_reminder(message: str) -> None:
    refused = reminder_asks.set_already(message, _set_before(), AFTERNOON)
    assert refused is not None and not refused.success
    # With no reminder in the chat, it may be a request.
    assert reminder_asks.set_already(message, [], AFTERNOON) is None
    # The reminder has gone off by then.
    assert reminder_asks.set_already(message, _set_before(), NIGHT) is None


def test_a_reminder_set_without_the_model_counts_too() -> None:
    chat = _chat("remind me in 20 minutes to stretch", TOOL_SAID)
    assert reminder_asks.set_already("別忘了提醒我", chat, AFTERNOON) is not None


@pytest.mark.parametrize(
    "message",
    [
        "記得提我食藥",
        "別忘了提醒我交功課",
        "記得三十分鐘後提我呀",
        "記得九點提我",
        "記得聽日再提我",
        "don't forget to remind me to call mum",
        "don't forget to remind me at 9pm",
        "don't forget to remind me tomorrow",
        "提醒我",
    ],
)
def test_a_new_task_day_or_time_is_a_new_reminder(message: str) -> None:
    assert reminder_asks.set_already(message, _set_before(), AFTERNOON) is None


@pytest.mark.parametrize(
    "earlier",
    [
        _chat("when does the library close", "It closes at 22:00."),
        _chat("提我熄爐", "你想幾點提你？"),
        # Jarvis only speaks of one.
        _chat("exam at 3pm", "Good luck at 3pm. Let me know if you want a reminder."),
        _chat("五點提我打俾阿媽", "抱歉，五點的提醒未能設定。"),
        _chat("what reminders do I have", "You have no reminders after 5pm."),
        _set_before("取消佢", "好，已取消提醒。"),
    ],
)
def test_no_reminder_is_there(earlier) -> None:
    assert reminder_asks.set_already("別忘了提醒我", earlier, AFTERNOON) is None


def test_a_refused_call_names_no_time_that_is_set() -> None:
    chat = [
        *_chat(ASK),
        Message(role=Role.TOOL, content=_refused(ASK, "18:30"), name="reminder_set"),
        Message(role=Role.ASSISTANT, content="對不起。"),
    ]
    assert reminder_asks.owed(ASK, "好的。", [], chat)
