"""Set the reminder that the user asked for and the model did not set.

A local model sometimes answers 八點半提我熄爐 with "好，我會在 20:30 通知你" and
calls no tool. Jarvis does nothing later by itself, so the user waits for a
notification that never comes.

What a reply says is not judged here. Sentences about reminders are too many
to tell apart: "the reminder will no longer go off" and "the bank says you
will receive an alert" promise nothing. ``owed`` goes by three plain facts:

- the user's own message, as it was typed, asks for a reminder and gives a
  time of day or a stretch of time ("at 8:30pm", 二十分鐘後);
- Jarvis has not named that time earlier in the chat, so a reminder that is
  there, or one that was cancelled, cannot be the one that is meant;
- no reminder tool ran in this turn, and none waits for the user's yes.

A reply that asks the user something is left alone all the same: to 八點提我食藥
the model may rightly ask 上午定下午？, and told to set the reminder it guessed.

The agent then asks the model once more (``NUDGE``). A reminder that the model
then asks for at another time than the user's is refused (``other_time``). If
there is still no reminder, ``told`` adds a line that says so.

Three checks stand before every reminder the model asks for, its first try too:

- ``wrong_time`` refuses a time that contradicts the one in the user's message,
  and names the right one. The model wrote 18:30 for 八點半 in half of its tries.
- ``set_already`` refuses a second reminder for 別忘了提醒我, which speaks of the
  one that is there.
- ``from_a_text`` refuses a reminder whose words are a text to work on:
  "translate into English: 八點半提我熄爐".

A right time that is refused is worse than a wrong one that is missed, because
the model then sets what the refusal names. So each check reads only messages
that leave no doubt, and leaves the call alone for every other one.

Every other reply is left as it is. A case that is missed costs what it did
before, while a wrong one could bring back a reminder that the user has
cancelled, so each rule below says no when it is not sure.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import datetime
from typing import Any, NamedTuple, Optional

from openjarvis.agents import chinese_phrases, tool_requests
from openjarvis.core.chinese import has_chinese
from openjarvis.core.types import Message, Role, ToolResult
from openjarvis.reminders import chinese_times
from openjarvis.reminders.chinese_times import (
    CLOCK,
    DAY,
    NUMBER,
    ONES,
    PART,
    REPEAT,
    SPAN,
)
from openjarvis.reminders.repeats import parse_repeat
from openjarvis.reminders.timeparse import (
    TimeParseError,
    find_repeat,
    parse_relative,
    parse_when,
    with_clock_times,
)

# Tried on the real model. "With the time from the user's newest message" made
# it take the time of the clock note, or write 18:30 for 八點半.
NUDGE = (
    "No reminder is set for this. You did not call reminder_set in this turn, so "
    "nothing will notify the user. Call reminder_set now, with the text and the "
    "time that the user's newest message asks for. That is not the time in its "
    '"(Now: ...)" note. Write the time in English with the same hour and '
    'minutes that the user said, such as "7:15", "7:15pm" or "in 10 minutes", and '
    "do not change it to another hour. Keep the text in the user's language. Do "
    "not write that a reminder is set, and do not promise one, before the tool "
    "has answered. If the time or the text is unclear, ask the user for it "
    "instead."
)
# What the model reads when it then asks for a reminder at another time.
OTHER_TIME = (
    "Not set: that is not the time the user asked for. Call reminder_set again "
    'and write "when" in English with the same hour and minutes that the user '
    'said, such as "7:15", "7:15pm" or "in 10 minutes". Do not take the time '
    'from the "(Now: ...)" note.'
)

_NOT_SET = (
    "(Correction: no reminder was set, so nothing will notify you. Please ask "
    "once more.)"
)
_NOT_SET_CHINESE = "（更正：沒有設定提醒，所以到時不會有通知。請再說一次。）"
# Only what is known here: one may stand from another chat, or from before a restart.
_NOT_HERE = "No reminder was set with this reply."
_NOT_HERE_CHINESE = "這次回覆沒有設定提醒。"
NOTES = (_NOT_SET, _NOT_SET_CHINESE, _NOT_HERE, _NOT_HERE_CHINESE)

# What the other two folds leave in Traditional and the patterns below use.
_MORE = str.maketrans(
    "鬧記設幫請煩託屆話頭刪講譯傳總訴別於樣説說潤飾語錯麼開間關",
    "闹记设帮请烦托届话头删讲译传总诉别于样说说润饰语错么开间关",
)

_SENTENCE = re.compile(r"(?<=[.!?;])\s+|[。！？；\n]+")
_CLAUSE = re.compile(r"[，,、;；…]+|\.{3}|\s-\s")

# ----------------------------------------------------------------------------
# Times
# ----------------------------------------------------------------------------

_TIME = re.compile(
    r"(?P<h>\d{1,2})[:：.](?P<m>\d{2})"
    r"|(?a:\b)(?P<h12>\d{1,2})\s*(?:am|pm|a\.m\.|p\.m\.)"  # Also in 聽日3pm.
    r"|\bat\s+(?P<at>\d{1,2})\b(?![:：.]\d)"
    rf"|(?P<zh>{NUMBER})\s*(?:点|时)(?:钟)?(?P<zm>半|{NUMBER}(?![\d零一二两三四五六七八九十廿个次位日天月号人件只]))?"
    rf"|(?P<span>{NUMBER}|半)\s*"
    r"(?P<unit>分钟|小时|个钟|粒钟|个字|minutes?|mins?|hours?|hrs?)"
    r"|\b(?P<words>half an hour|an hour)\b",
    re.IGNORECASE,
)

_QUARTER = re.compile(r"(?<=[点时])([一三])刻")
# 星期二十二點 is 12:00 on a Tuesday, and not 22:00.
_DAY_THEN_HOUR = re.compile(
    rf"({REPEAT}|(?:星期|礼拜|周)[一二三四五六日天])(?=[{ONES}十]+[点时])"
)


def _fold(text: str) -> str:
    text = chinese_times.fold(chinese_phrases.fold(text or "")).translate(_MORE)
    text = _DAY_THEN_HOUR.sub(r"\1 ", text)
    # The patterns below read 七點十五分, and not 七點一刻.
    text = _QUARTER.sub(lambda m: {"一": "十五分", "三": "四十五分"}[m[1]], text)
    return with_clock_times(text)  # "At ten to 7" is 6:50.


def _number(text: str) -> int:
    return 30 if text == "半" else chinese_times.number(text)


def _clock(match: re.Match[str]) -> tuple[int, int]:
    """The hour as it was said, and the minutes, of a time of day in ``_TIME``."""
    hour = match["h"] or match["h12"] or match["at"] or match["zh"]
    return _number(hour), _number(match["m"] or match["zm"] or "0")


def _is_clock(match: re.Match[str]) -> bool:
    return not (match["span"] or match["words"])


def _times(text: str) -> set[tuple[str, int, int]]:
    """The times of day and the stretches of time in *text*, written one way."""
    found = set()
    for match in _TIME.finditer(_fold(text)):
        if match["words"]:
            found.add(("in", 30 if "half" in match["words"].lower() else 60, 0))
            continue
        if match["span"]:
            # In minutes, so that 半個鐘 and "in 30 minutes" are one time.
            unit = match["unit"].lower()
            each = 5 if unit == "个字" else 1 if unit[0] in "分m" else 60
            share = 0.5 if match["span"] == "半" else _number(match["span"])
            found.add(("in", int(share * each), 0))
            continue
        hour, minute = _clock(match)
        # 8:30pm and 20:30 are the same reminder.
        found.add(("at", hour % 12, minute))
    return found


# ----------------------------------------------------------------------------
# A message that asks for a new reminder
# ----------------------------------------------------------------------------

# "Remind me at 5", not "remind me what's on at 5" or "remind me of the plan".
_ENGLISH_ASK = re.compile(
    r"\b(?:remind|wake) me\s+(?:again\s+|up\s+)?(?:(?:to|at|in|on|by|around|"
    r"after|before|every|each|tomorrow|tonight|today|this|next)\b(?!\s+(?:what|which|who|how)\b)|\d"
    r"|about\s+(?!what|who|how|where|why|which|when|whether|if)\b)"
    r"|\b(?:set|create|add|make|schedule)\s+(?:me\s+)?(?:up\s+)?"
    r"(?:an?|another|one more)\s+(?:new\s+)?(?:reminder|alarm)\b"
    r"|\b(?:i need|i want|i'd like|i would like|give me)\s+(?:an?|another)\s+"
    r"(?:reminder|alarm)\b",
    re.IGNORECASE,
)
# All that may stand before it: a please, a time, "don't forget to". Any other
# word makes it someone else's reminder, a question or a "don't".
_ENGLISH_LEAD = re.compile(
    r"(?:\s|please|pls|kindly|hey|hi|ok|okay|oh|so|now|and|then|also|but|just|yes|"
    r"yeah|sure|right|well|alright|great|good|thanks|thank you|jarvis|koi|"
    r"can you|could you|would you|will you|i need you to|i want you to|"
    r"i'd like you to|i would like you to|(?:don'?t|do not) forget to|"
    r"remember to|make sure (?:you|to)|be sure to|"
    r"at|by|around|in|on|after|this|next|every|each|tomorrow|tonight|today|"
    r"morning|afternoon|evening|noon|midnight|half|an?|"
    r"\d{1,2}(?:[:.]\d{2})?|am|pm|a\.m\.|p\.m\.|minutes?|mins?|hours?|hrs?|"
    r"(?:mon|tues|wednes|thurs|fri|satur|sun)day)*",
    re.IGNORECASE,
)

_CHINESE_ASK = re.compile(
    # 提咗我 and 提醒了我 tell of the past, and 提我老婆 is about someone else.
    r"(?:提醒(?:一下|下)?我|提一?提我|提返?我|通知我|叫醒?我|嗌我|喊我)"
    r"(?![咗了过老个的嘅阿啲])"
    r"|(?:设定?|设置|加|开|整|建立)(?:一?个|返个)?(?:提醒|闹钟)"
)
_CHINESE_LEAD = re.compile(
    rf"(?:\s|{CLOCK}|{SPAN}|{DAY}|{REPEAT}|{PART}"
    r"|请|麻烦|唔该|拜托|帮我|同我|替我|你|您|可以|可唔可以|可不可以|能不能|能否|"
    r"可否|记得|记住|唔好唔记得|不要忘记?了?|别忘记?了?|千万|到时候?|届时|喺|在|于|"
    r"之后|以后|后|左右|前|再|又|都|也|仲要|还要|就|先|要|另外|同埋|然后|跟住|"
    r"好的?|ok|嗯|啊|呀|喂|jarvis|koi)*",
    re.IGNORECASE,
)
# 提我一下八點有咩節目 asks what is on, not for a reminder.
_CHINESE_WHAT = re.compile(
    r"咩|乜|什么|甚么|几时|几点|点解|为什么|为何|有冇|有没有|是否|系咪|是不是|"
    r"边个|边度|哪|谁|定系?|还是|抑或"
    # 八點半提我嗰個唔要 speaks of the reminder that is there.
    r"|嗰个|果个|那个|未[呀啊吖]?$"
)
# In another sentence, these make the words that ask a text to work on: "Here
# is my note. Remind me at 5pm to call mum. Make it sound formal."
_TEXT = (
    r"\b(?:wrote|note|say|translate|summari[sz]e|rewrite|fix|correct|grammar|formal)\b"
    r"|[:：](?=\s|$)|[\"“”「」『』]|写|译|改|总[结結]|摘要|讲|(?<![电電])话"
)
_A_TEXT = re.compile(_TEXT, re.IGNORECASE)
# Before the words that ask, in the same sentence, more words do: a message for
# someone else or a complaint, as in "write to John, remind me at 5".
_NOT_TO_JARVIS = re.compile(
    rf"{_TEXT}|\b(?:write|text|email|message|letter|send|reply|answer|tell|ask|"
    r"asked|told|said|says?|forgot|supposed|didn'?t|did not)\b"
    r"|发|传|寄|问|叫|告诉|冇|没有|头先|刚才|之前",
    re.IGNORECASE,
)
# What a later part of the message starts with when it takes the request back:
# "actually no, don't bother", 唔使喇, 算啦, 等等. Not 唔好唔記得 or "don't let
# me forget", which ask once more.
_SECOND_THOUGHT = re.compile(
    r"(?:actually|sorry|on second thought|nope\b|wait\b|stop\b|undo\b|ignore\b|"
    r"leave it|do not\b|don'?t\b(?!\s+(?:let|forget|miss|be late)\b)"
    # "No, 6pm" and "no wait", not "no excuses".
    r"|no(?:\s*$|\s+(?:wait|sorry|actually|thanks|need|don'?t)\b))"
    r"|(?:都[系係]|[还還]是|不如)?(?:唔使|唔洗|唔好(?!唔记得|忘|[迟遲])|唔要|"
    # 唔係 alone puts it right, 唔係會落雨 gives the reason.
    r"唔[系係][啦喇呀]?$|不用|不要(?!忘|[迟遲])|不是|算|等等|别(?:了|啦|提|设|管))",
    re.IGNORECASE,
)
# "Don't forget to remind me in 20 minutes" may be about a reminder that is set.
_REMEMBER = re.compile(r"forget|remember|make sure|be sure|记得|记住|忘", re.IGNORECASE)
_CLOCK_NOTE = re.compile(r"\s*\(Now: [^\n]*\)\s*$")
# "Remind me at 5? No, cancel that."
_TAKEN_BACK = re.compile(
    r"\b(?:cancel|delete|remove|never\s?mind|forget (?:it|that)|scrap (?:it|that))\b"
    r"|取消|删|算了|唔使了|不用了",
    re.IGNORECASE,
)


def _asks_in_english(sentence: str) -> bool:
    for match in _ENGLISH_ASK.finditer(sentence):
        *earlier, lead = _CLAUSE.split(sentence[: match.start()])
        if _ENGLISH_LEAD.fullmatch(lead) and not _NOT_TO_JARVIS.search(
            " ".join(earlier)
        ):
            return True
    return False


def _asks_in_chinese(sentence: str) -> bool:
    earlier = ""
    for clause in _CLAUSE.split(sentence):
        match = _CHINESE_ASK.search(clause)
        if (
            match is not None
            and not _CHINESE_WHAT.search(clause)
            and not _NOT_TO_JARVIS.search(earlier)
            and _CHINESE_LEAD.fullmatch(clause[: match.start()])
        ):
            return True
        earlier += clause
    return False


def _asked_times(message: str, named: bool = False) -> set[tuple[str, int, int]]:
    """The times that *message* asks for a reminder at, or none.

    The time has to stand in the sentence that asks, so the clock note at the
    end of a message is never taken for one. A message of several lines holds
    pasted text more often than a request, and is left alone. With *named*,
    Jarvis has named a time earlier in the chat, and "don't forget to" before
    the words that ask may be about that reminder.
    """
    message = _CLOCK_NOTE.sub("", message).strip()
    if "\n" in message or _TAKEN_BACK.search(_fold(message)):
        return set()
    if not tool_requests.asks_for(message, "reminder_set"):
        return set()
    times: set[tuple[str, int, int]] = set()
    sentences = [_fold(part) for part in _SENTENCE.split(message) if part.strip()]
    for place, sentence in enumerate(sentences):
        asks = _asks_in_chinese if has_chinese(sentence) else _asks_in_english
        if not asks(sentence):
            continue
        words = _CHINESE_ASK.search(sentence) or _ENGLISH_ASK.search(sentence)
        if words is None:
            continue
        before = " ".join(sentences[:place])
        if _A_TEXT.search(" ".join([before, *sentences[place + 1 :]])):
            return set()
        if named and _REMEMBER.search(f"{before} {sentence[: words.start()]}"):
            return set()
        # "Remind me at 5pm to call mum, actually don't."
        later = [sentence[words.end() :], *sentences[place + 1 :]]
        parts = [part for text in later for part in _CLAUSE.split(text)][1:]
        if any(_SECOND_THOUGHT.match(part.strip()) for part in parts):
            return set()
        times |= _times(sentence)
    return times


# ----------------------------------------------------------------------------
# Times that Jarvis has named before
# ----------------------------------------------------------------------------

# How a reminder tool, or a check in this file, says that nothing was set.
_REFUSED = ("Not set", "Not done", "Nothing was ")
_SPOKEN = re.compile(r"[^。！？!?\n]+[。！？!?]?")


def _named_before(earlier: Sequence[Message]) -> set[tuple[str, int, int]]:
    """The times in Jarvis's earlier replies and in what its reminder tools said.

    A question sets nothing ("Shall I remind you at 8:30pm?"), and neither did
    a reply that ends with the line that no reminder was set.
    """
    times: set[tuple[str, int, int]] = set()
    for message in earlier:
        text = message.text or ""
        if message.role == Role.TOOL and (message.name or "").startswith("reminder_"):
            if not text.startswith(_REFUSED):
                times |= _times(text)
        elif message.role == Role.ASSISTANT and not any(n in text for n in NOTES):
            for spoken in _SPOKEN.findall(text):
                if not spoken.rstrip().endswith(("?", "？")):
                    times |= _times(spoken)
    return times


def can_set(tools: Sequence[Any]) -> bool:
    """Whether an agent with *tools* can set a reminder at all."""
    return any(tool.spec.name == "reminder_set" for tool in tools)


def owed(
    asked: str,
    reply: str,
    results: Sequence[ToolResult],
    earlier: Sequence[Message],
    waiting: Optional[ToolResult] = None,
) -> bool:
    """Whether the user's message *asked* for a new reminder that is not set.

    *reply* is what the model answered, *results* are the tool results of this
    turn, *earlier* is the chat before the reply, and *waiting* the held call
    that the reply will end with a question about, if there is one.
    """
    named = _named_before(earlier)
    times = _asked_times(asked, bool(named))
    if not times or "?" in reply or "？" in reply:
        return False
    refused = any(result.metadata.get("other_time") for result in results)
    for result in results:
        held = result.metadata.get("unasked") or result.metadata.get("other_time")
        if result.tool_name.startswith("reminder_") and not held:
            # Set, looked up or cancelled, or refused with a reason the model
            # has read.
            return False
    if waiting is not None and waiting.tool_name == "reminder_set":
        # A yes to the question sets it.
        return False
    if any(kind == "in" for kind, _, _ in times):
        # "In 20 minutes" is a new time whenever it is said.
        return True
    # A refused call shows that a new reminder was meant.
    return refused or not times <= named


def other_time(asked: str, arguments: str) -> Optional[ToolResult]:
    """The refusal of a reminder at a time that *asked* does not name, or None.

    For the call the model makes after ``NUDGE``. *arguments* are the settings
    of that call as JSON. A time that cannot be read here is left to the tool.
    """
    try:
        when = json.loads(arguments or "{}").get("when")
    except (AttributeError, TypeError, ValueError):
        return None
    times = _times(when) if isinstance(when, str) else set()
    if times <= _asked_times(asked):
        return None
    return ToolResult(
        tool_name="reminder_set",
        content=OTHER_TIME,
        success=False,
        metadata={"other_time": True},
    )


# ----------------------------------------------------------------------------
# A reminder at a time that contradicts the user's message
# ----------------------------------------------------------------------------

_PART_OF_DAY = (
    r"(?:\b(?:morning|afternoon|evening|night|tonight|noon|midday|midnight)\b"
    r"|朝早|早上|上午|上昼|今朝|听朝|明早|每朝|清晨|凌晨|早晨|中午|下午|下昼|晏昼|"
    r"夜晚|晚上|今晚|听晚|明晚|每晚|明朝|"
    # The night after tomorrow. In 三日后晚八点 and 放工后晚上 the 后 is "after".
    r"(?:(?<![\u4e00-\u9fff])|(?<=[我喺在于该请]))大?后[晚朝](?![上早头饭餐])|"
    r"晚(?![饭飯餐安]))"
)
_NAMED_DAY = (
    r"(?:\b(?:today|tomorrow|tmrw?|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|"
    r"weekdays?|weekends?|every|each|daily|day)\b"
    r"|今日|今天|听日|明天|明日|大?后[天日]|每日|每天|逢|"
    r"(?:下个?|每个?|今个)?(?:星期|礼拜|周)[一二三四五六日天末])"
)
_DAY_WORDS = rf"(?:{_PART_OF_DAY}|{_NAMED_DAY}|\b(?:in the|on|this|next)\b|[\s,，])*"
_SAYS_DAY = re.compile(rf"{_PART_OF_DAY}|{_NAMED_DAY}")
_DAY_BEFORE = re.compile(rf"(?:{_PART_OF_DAY}|{_NAMED_DAY})[\s,，]*$")
_ASK_WORDS = re.compile(
    r"\b(?:remind|wake) me(?: again| up)?\b|\breminders?\b|\balarms?\b"
    r"|提醒(?:一下|下)?我?|提一?提我|提返?我|通知我|叫醒?我|嗌我|喊我|闹钟"
)
_WAKING = re.compile(r"\bwake\b|叫醒|嗌醒")
# What may stand between the words that ask and the time, on either side, and
# after a time that follows them. "Remind me at 5pm in London" is not read here,
# and neither is 提我五點去接阿仔, which may be for a little earlier.
_TO_THE_TIME = re.compile(rf"{_DAY_WORDS}(?:\b(?:at|for|around)\b|喺|在|于|\s)*")
_TO_THE_ASK = re.compile(
    rf"{_DAY_WORDS}(?:\b(?:please|pls|can you|could you|would you|will you)\b|"
    r"请|麻烦|唔该|拜托|你|您|帮我|可以|可唔可以|可不可以|记得|就|正|整|[\s,，])*"
)
# 八點半熄爐，提我: the words that ask come after a comma, with what to do before it.
_APART = re.compile(rf"[^\s,，。]{{1,12}}[,，]{_TO_THE_ASK.pattern}")
# And after them nothing more: in 八點飛機，提我出門 the time is that of the flight.
_NOTHING_MORE = re.compile(
    r"(?:一下|下|呀|啊|啦|喇|吖|吧|唔该|谢谢|多谢|thanks|please|[\s,，。.!！~])*$"
)
_AFTER_THE_TIME = re.compile(
    rf"(?:\s*o'?clock\b)?{_DAY_WORDS}(?:$|[.!?:;：。！？；\-\"“「]|"
    r"(?:to|that|about|please|pls|so|because|thanks|thank)\b)"
)
# Not a time of its own: 八點嘅會, 八點前, 八點到九點. And not one that can be
# read in one way only: 八點三 is a quarter past, 八點十 is ten to nine.
_NOT_A_TIME = re.compile(
    r"嘅|的|个|开始|开门|关门|截止|(?:之|以)?[前后]|左右|到|至|[一三]刻|几|"
    r"[零一二两三四五六七八九十廿\d]"
)
_CANTONESE_MINUTE = re.compile(r"[点时](?:[一二三四五六七八九]|十一?|\d)$")
# Anywhere else in the message, these may speak of another time.
_ANOTHER_TIME = re.compile(
    r"\d|[零一二两三四五六七八九十廿半](?:点|时|分|刻|个|、)"
    r"|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|half|"
    r"quarter|past|before|after|until|till|between|from|earlier|early|later|late|"
    r"ahead|then|when|once|while|also|another|instead|not|or|if|unless|time|"
    r"minutes?|hours?|days?|weeks?|soon|bit|utc|gmt|bst)\b"
    r"|早[啲点些]|早少少|早一|提早|迟|前|后|完|放工|收工|放学|同埋|另外|仲有|还有|"
    r"跟住|然后|再|又|[阵陣]|定系|还是|或|如果|改|唔系|不是|时间|到时|推"
)
_NEARLY = 2  # Minutes that "in 6 hours and 25 minutes" may be out.


class _Said(NamedTuple):
    """The one time that a message asks for a reminder at."""

    hour: int
    minute: int
    exact: bool  # "5pm" and "17:00", not "5".
    day: bool  # Whether a day or a part of the day stands with it.
    waking: bool = False  # "Wake me at 7", which is seldom for the evening.
    apart: bool = False  # 八點半開會，提我, which may be for a little earlier.
    words: str = ""  # The time as it was said, with the day beside it.

    def minutes(self) -> set[int]:
        """The minutes of the day it may be, morning and evening alike."""
        first = self.hour * 60 + self.minute
        return {first} if self.exact else {first, (first + 720) % 1440}

    def as_told(self, now: datetime) -> str:
        """How to name it to the model: 5 is the next 5 o'clock to come."""
        hour, minute = self.hour, self.minute
        if self.exact:
            pass
        elif self.day:
            return f"{hour % 12 or 12}:{minute:02d}"
        elif self.waking and 4 <= hour < 12:
            return f"{hour}:{minute:02d}am, unless they mean a nap"
        else:
            hour = parse_when(f"{hour % 12 or 12}:{minute:02d}", now).hour
        half = "pm" if hour >= 12 else "am"
        return f"{hour % 12 or 12}:{minute:02d}{half}"


def _said_time(message: str) -> Optional[_Said]:
    """The time of day that *message* asks for a reminder at, or None.

    None unless it holds one request, one time that belongs to it, and nothing
    that may speak of another.
    """
    if not any(kind == "at" for kind, _, _ in _asked_times(message)):
        return None
    text = _fold(_CLOCK_NOTE.sub("", message).strip()).lower()
    asks, times = list(_ASK_WORDS.finditer(text)), list(_TIME.finditer(text))
    if len(asks) != 1 or len(times) != 1 or not _is_clock(times[0]):
        return None
    ask, time, apart = asks[0], times[0], False
    hour, minute = _clock(time)
    # "5:30 pm", where the time is read without its pm.
    half = re.compile(r"\s*([ap])\.?m(?a:\b)\.?").match(
        text, time.end("h12") if time["h12"] else time.end()
    )
    end = max(time.end(), half.end() if half else 0)
    end += text.startswith("分", end)
    if not (0 <= hour < 24 and 0 <= minute < 60) or (half and not 1 <= hour <= 12):
        return None
    if ask.start() < time.start():
        if not _TO_THE_TIME.fullmatch(text, ask.end(), time.start()):
            return None
    elif not _TO_THE_ASK.fullmatch(text, end, ask.start()):
        apart = _APART.fullmatch(text, end, ask.start()) is not None
        if not (apart and has_chinese(ask[0]) and _NOTHING_MORE.match(text, ask.end())):
            return None
    if _CANTONESE_MINUTE.search(time[0]) and text[end - 1] != "分":
        return None
    if ask.start() < time.start() and not _AFTER_THE_TIME.match(text, end):
        return None
    if _NOT_A_TIME.match(text, end):
        return None
    if re.search(rf"(?<!星期)(?<!礼拜)(?<!周)[{ONES}十]、?$", text[: time.start()]):
        # 五六點 is one or the other.
        return None
    # The day words beside the time belong to it.
    start = time.start()
    while beside := _DAY_BEFORE.search(text, 0, start):
        start = beside.start()
    close = re.compile(_DAY_WORDS).match(text, end)
    until = close.end() if close else end
    elsewhere = f"{text[:start]} {text[until:]}"
    # "No, at 5pm" puts a time right, and names no other.
    elsewhere = re.sub(r"^(?:唔[系係]|不是|no)[\s，,]+", "", elsewhere)
    if _ANOTHER_TIME.search(elsewhere) or _SAYS_DAY.search(elsewhere):
        return None
    exact = bool(half) or hour > 12 or hour == 0
    if half:
        hour = hour % 12 + (12 if half[1] == "p" else 0)
    day = bool(_SAYS_DAY.search(text[start:until]))
    if apart and _SAYS_DAY.search(re.sub("今[晚日天]", "", text[start:until])):
        return None  # 聽日八點考試，提我 may be for the evening before.
    return _Said(
        hour, minute, exact, day, bool(_WAKING.search(ask[0])), apart, text[start:until]
    )


def _due(when: str, now: datetime) -> Optional[tuple[int, int]]:
    """The minute of the day that the tool reads in *when*, and how far it may be
    out, or None when the tool sets nothing for it."""
    try:
        if find_repeat(when, any_word=True):
            repeat = parse_repeat(when)
            return repeat.hour * 60 + repeat.minute, 0
        due = parse_when(when, now)
        return due.hour * 60 + due.minute, _NEARLY if parse_relative(when) else 0
    except TimeParseError:
        return None


# 聽晚, 後日: which day that is needs no guess, as 星期五 and 下星期 may.
_A_NEAR_DAY = re.compile(r"[今听聽明后後][日天晚朝早]")
_HALF_NAMED = re.compile(r"上[昼晝午]|下[昼晝午]|晏昼|[朝早晚]|凌晨|中午|半夜")


def _in_chinese_as_told(said: _Said, when: str, now: datetime) -> Optional[str]:
    """The time and day that 聽晚八點 names, if *when* is on another or half a day off.

    The model writes "23 December at 20:00" for it on the 23rd.
    """
    if said.apart or not has_chinese(said.words) or find_repeat(when, any_word=True):
        return None
    right = chinese_times.in_english(said.words)
    try:
        meant, due = parse_when(right or "", now), parse_when(when, now)
    except TimeParseError:
        return None
    # After midnight, 今晚 and 聽日 can be either day.
    day_off = (
        now.hour >= 5 and _A_NEAR_DAY.search(said.words) and meant.date() != due.date()
    )
    half_off = _HALF_NAMED.search(said.words) and meant.hour != due.hour
    return right if day_off or half_off else None


def _shared(text: str, message: str) -> bool:
    """Whether most of the reminder's *text* stands in *message*."""
    text, message = _fold(text).lower(), _fold(message).lower()
    words = re.findall(r"[a-z0-9']+", text)
    there = set(re.findall(r"[a-z0-9']+", message))
    pairs = [a + b for a, b in zip(text, text[1:]) if min(a, b) > "\u2e80"]
    said = sum(w in there for w in words) + sum(p in message for p in pairs)
    return 2 * said > len(words) + len(pairs)


def wrong_time(
    asked: str,
    arguments: str,
    earlier: Sequence[Message],
    now: datetime,
    results: Sequence[ToolResult] = (),
) -> Optional[ToolResult]:
    """The refusal of a reminder whose time contradicts the user's, or None.

    For every ``reminder_set`` call, whose settings are *arguments* as JSON.
    *asked* is the user's message, *earlier* the chat before it, *now* the time
    the model was told, and *results* are the tool results of this turn.

    A reminder that this message does not speak of may be for a time that was
    agreed on earlier: "yes, and remind me at 5pm to call mum".
    """
    try:
        given = json.loads(arguments or "{}")
        when, text = given.get("when"), str(given.get("text") or "")
        snooze = str(given.get("snooze")).lower() == "true"
    except (AttributeError, TypeError, ValueError):
        return None
    if snooze or not isinstance(when, str):
        return None
    now = now.replace(tzinfo=None)
    due, said = _due(when, now), _said_time(asked)
    if due is None or said is None:
        return None
    minutes, slack = due
    right = None
    if any((minutes - m + slack) % 1440 <= 2 * slack for m in said.minutes()):
        right = _in_chinese_as_told(said, when, now)
        if right is None:
            return None
    with_day = ""
    if right is None:
        slip = (said.hour % 12 + (12 if said.exact else 10)) * 60 + said.minute
        if said.apart and (minutes - slip) % (720 if said.exact else 1440):
            return None  # Not 18:30 for 八點半, so chosen as the time to be told.
        agreed = set().union(
            *(_times(m.text) for m in earlier if m.role != Role.SYSTEM)
        )
        if ("at", minutes // 60 % 12, minutes % 60) in agreed and not _shared(
            text, asked
        ):
            return None
        right = said.as_told(now)
        with_day = ", with the day or part of the day that the user named" * said.day
    content = (
        f"Not set: {when} is not the time the user "
        f"asked for. The user asked for {right}. Call reminder_set again with that as "
        f'"when"{with_day}.'
    )
    if sum(bool(r.metadata.get("other_time")) for r in results) >= 2:
        content = (
            f"Not set: the user asked for {right}. Do not call reminder_set again. "
            "Tell the user that no reminder is set, and ask them to say the time "
            "once more."
        )
    return ToolResult(
        tool_name="reminder_set",
        content=content,
        success=False,
        metadata={"other_time": True},
    )


# ----------------------------------------------------------------------------
# A reminder that is there already
# ----------------------------------------------------------------------------

_SET_ALREADY = (
    "Not set again: a reminder was set earlier in this chat, and the user only asks "
    "you not to forget it. Tell the user that it is set, and for when. Look with "
    "reminder_list first if you are not sure."
)
# What the tool says, and Jarvis when it answers without the model. What the
# model says of a reminder is no proof that there is one.
_WAS_SET = re.compile(
    r"Reminder #\d+ (?:is already )?set for (?P<at>\d\d:\d\d)\b"
    r"(?:[^\n]{0,60}?\([A-Z][a-z]{2} (?P<day>\d\d [A-Z][a-z]{2})\))?"
)
# All that may follow the words that ask when no task is named.
_NO_TASK = re.compile(
    r"(?:\s|[.!~,。！～，…]|\b(?:at|in|on|by|to|then|that|it|about|of|please|pls|"
    r"ok|okay|thanks|thank you|later|today|tonight|tomorrow)\b|啊|呀|喔|哦|噢|啦|喇|"
    r"了|吧|嘛|㗎|唔该|谢谢|多谢)*",
    re.IGNORECASE,
)


def _still_to_come(set_for: re.Match[str], now: datetime) -> bool:
    """Whether the reminder in a tool's answer has yet to go off."""
    if set_for["day"] is None:
        return False
    at = f"{now.year} {set_for['day']} {set_for['at']}"
    try:
        due = datetime.strptime(at, "%Y %d %b %H:%M")
    except ValueError:
        return False
    # In December, a day in January is in the next year.
    return due > now or (now - due).days > 180


def set_already(
    asked: str, earlier: Sequence[Message], now: datetime
) -> Optional[ToolResult]:
    """The refusal of a second reminder for "don't forget to remind me", or None.

    Only when *asked* names nothing to be reminded of, no day and no other time
    than the chat before it, *earlier*, in which the reminder tool has set one
    that is still to come at *now*.
    """
    text = _fold(_CLOCK_NOTE.sub("", asked).strip())
    ask = _CHINESE_ASK.search(text) or re.search(r"\bremind me\b", text, re.I)
    if ask is None or not _REMEMBER.search(text[: ask.start()]):
        return None
    if _SAYS_DAY.search(text.lower()) or re.search(r"again|再|又", text, re.I):
        return None
    lead = _CLAUSE.split(text[: ask.start()])[-1]
    if not any(p.fullmatch(lead) for p in (_ENGLISH_LEAD, _CHINESE_LEAD)):
        return None
    if not _NO_TASK.fullmatch(_TIME.sub(" ", text[ask.end() :])):
        return None
    now = now.replace(tzinfo=None)
    there: set[tuple[str, int, int]] = set()
    for message in earlier:
        spoken = message.text or ""
        if message.role == Role.SYSTEM:
            continue
        if message.name == "reminder_cancel" or _TAKEN_BACK.search(_fold(spoken)):
            there.clear()
        elif message.role != Role.USER:
            for set_for in _WAS_SET.finditer(spoken):
                if _still_to_come(set_for, now):
                    there |= _times(set_for["at"])
    said = set().union(*(_times(m.text) for m in earlier if m.role == Role.USER))
    if not there or not _times(text) <= there | {t for t in said if t[0] == "in"}:
        return None
    return ToolResult(
        tool_name="reminder_set",
        content=_SET_ALREADY,
        success=False,
        metadata={"set_already": True},
    )


# ----------------------------------------------------------------------------
# A text to work on
# ----------------------------------------------------------------------------

# Narrower than ``_TEXT``, which only ever makes the code leave a message alone:
# "Note: remind me at 5pm" and "fix the bike" are no work on a text.
_LANGUAGE = (
    r"(?:english|chinese|cantonese|mandarin|french|german|spanish|italian|japanese|"
    r"korean)"
)
_WORK = re.compile(
    r"\b(?:translat(?:e|ion)|proof-?read|rewrite|re-?phrase|reword|paraphrase|"
    r"summari[sz]e"
    r"|(?:fix|correct|improve|check|polish) (?:the |my )?(?:grammar|spelling|"
    r"punctuation)"
    r"|(?:fix|correct|improve|polish|edit|shorten)(?=\s*[:：]|\s+(?:this|it|the "
    r"following|my (?:english|wording|sentence|text|message|email))\b)"
    r"|make (?:this|it|the following)(?: \w+)? (?:formal|polite|shorter|natural|"
    r"friendly))"
    r"|译|改写|改(?:一?下|返|正)?(?:呢|这)?(?:句|段|文法|语法|错字)|润[色饰]|校对|"
    r"总结|摘要",
    re.IGNORECASE,
)
# Up to the text: "how do you say", 英文點講.
_HOW_TO_SAY = re.compile(
    r"\bhow (?:do|would|can|should|to) (?:(?:you|i|we) )?(?:say|write)[\s:\"“'‘]*"
    r"|\bwhat does[\s\"“'‘「]*"
    r"|[英中日法韩德]文系?(?:点样?|怎么样?|如何)(?:讲|说|写)[\s:：「]*",
    re.IGNORECASE,
)
_REMINDER = re.compile(rf"{_ENGLISH_ASK.pattern}|\bremind|{_CHINESE_ASK.pattern}", re.I)
# What may stand between the work and the colon when the text is all it is
# about. "Translate chapter 3: remind me at 5pm" may be a real reminder.
_ONLY_THE_TEXT = re.compile(
    r"(?:\s|[,，]|\b(?:this|it|that|these|the|following|text|sentences?|message|"
    r"email|wording|words?|paragraph|grammar|spelling|punctuation|and|or|of|for|me|"
    r"my|please|in|into|to|from|formally|politely|more|formal|polite|natural|better|"
    rf"british|american|traditional|simplified|{_LANGUAGE})\b|"
    r"[译翻改写成做为返下一呢这句段话文字英中日法韩德语普通广东粤繁简体正式啲点讲"
    r"说总结摘要润色饰校对错以帮我请把将啊呀])*",
    re.IGNORECASE,
)
_COLON = re.compile(r"[:：](?!\d)")
_QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|「[^」]*」|『[^』]*』")
# Tried on the real model: told only that nothing was set, it made a list entry
# of the text and forgot the translation.
_NOT_FROM_A_TEXT = (
    "Not done: nothing was set or added. The words about a reminder are part of the "
    "text that the user gave you to work on. Do that work now: write the result as "
    "your reply, and call no tool."
)


def _is_order(text: str, start: int) -> bool:
    """Whether the words at *start* open a clause, after a please at most."""
    lead = re.split(r"[.!?。！？，,;；:：\n]", text[max(0, start - 80) : start])[-1]
    lead = re.sub(r"(?:把|将)\w{0,6}$", "", lead)
    if len(lead) > 60 or re.search(r"\d{5}", lead):
        return False
    return any(p.fullmatch(lead) for p in (_ENGLISH_LEAD, _CHINESE_LEAD))


# For the end of the message itself. Without it the real model called the tool,
# and once that was refused it said "I've set a reminder" and translated nothing.
TEXT_NOTE = (
    "(The words about a reminder are part of the text to work on. They are not a "
    "request. Write the result as your reply, and call no tool.)"
)

# The tools that would make something of the words about a reminder.
_KEEPS_IT = ("reminder_set", "quick_list_add")
# More than the text: "translate this: thank you, and remind me at 5pm".
_MORE_THAN_THAT = re.compile(
    r"[.!?。！？\n]\s*\S|\b(?:and|also|then|plus)\b|同埋|另外|仲有|还有|跟住|然后|以及",
    re.IGNORECASE,
)


def is_a_text(message: str) -> bool:
    """Whether *message* is only a text to work on, which speaks of a reminder.

    "Translate this and remind me at 5pm to send it" asks for a reminder, and
    "Translate: good morning. Remind me at 5pm" may. Both are left alone.
    """
    text = _fold(_CLOCK_NOTE.sub("", message).strip())
    asks = list(_REMINDER.finditer(text))
    if len(asks) != 1:
        return False
    start = asks[0].start()
    for quote in _QUOTED.finditer(text):
        if quote.start() < start < quote.end():
            outside = f"{text[: quote.start()]}\n{text[quote.end() :]}"
            return bool(_WORK.search(outside)) and not _MORE_THAN_THAT.search(
                text[: quote.start()]
            )
    # The words that ask open the text: "translate: tomorrow at 5 remind me".
    head = None
    for how in _HOW_TO_SAY.finditer(text, 0, start):
        head = how.end() if _is_order(text, how.start()) else None
    if head is None:
        work = _WORK.search(text, 0, start)
        colon = _COLON.search(text, work.end(), start) if work else None
        if work is None or colon is None or not _is_order(text, work.start()):
            return False
        if not _ONLY_THE_TEXT.fullmatch(text, work.end(), colon.start()):
            return False
        head = colon.end()
    lead = text[head:start]
    return len(lead) <= 60 and any(
        p.fullmatch(lead) for p in (_ENGLISH_LEAD, _CHINESE_LEAD)
    )


def from_a_text(asked: str, tool: str) -> Optional[ToolResult]:
    """The refusal of a reminder that is part of a text to work on, or None.

    *asked* is the user's message. A list entry that *tool* would make of the
    reminder is refused too.
    """
    if tool not in _KEEPS_IT or not is_a_text(asked):
        return None
    return ToolResult(
        tool_name=tool,
        content=_NOT_FROM_A_TEXT,
        success=False,
        metadata={"unasked": True},
    )


def unset(results: Sequence[ToolResult]) -> bool:
    """Whether a reminder was refused for its time and none was set."""
    tried = [r for r in results if r.tool_name == "reminder_set"]
    return any(r.metadata.get("other_time") for r in tried) and not any(
        r.success for r in tried
    )


# "Reminder set for tomorrow at 9", "I've added milk and set a reminder for 9am",
# 已幫你設定提醒. Not "the page asks readers to set a reminder", and no offer.
_SAYS_SET = re.compile(
    r"^\W*(?:(?:ok|okay|sure|done|great|got it)\W+)?(?:a |the |your )?"
    r"(?:reminder|alarm)s?"
    r"(?: (?:is|are|has been|have been))?(?: now)? set\b"
    r"|\b(?:i|i['’]ve|i have)\b[^.!?\n]{0,80}?\b(?:set|created|added|scheduled)"
    r"(?: up)? (?:a|an|the|your|another) (?:\w+ ){0,2}?(?:reminder|alarm)s?\b"
    r"|^\W*(?:added|set|created|scheduled)\b[^.!?\n]{0,80}?\b"
    r"(?:a|the|your) (?:reminder|alarm)s?\b"
    # "I've added it to your tasks, with a reminder for tomorrow at 9".
    r"|\b(?:i|i['’]ve|i have) (?:\w+ )?(?:set|created|added|put|saved)\b[^.!?\n]{0,80}?"
    r"\b(?:with|and) (?:a|the) (?:\w+ ){0,2}?(?:reminder|alarm)s? "
    r"(?:set|for|at|on|today|tonight|tomorrow)\b"
    r"|(?:已|帮你|为你|为您|帮您)[^。！？\n]{0,30}?(?:设[定置好咗了]|加[咗了入])"
    r"[^。！？\n]{0,20}?(?:提醒|闹钟)|(?:提醒|闹钟)(?:已经?)?(?:设[定置]?[好咗了])",
    re.IGNORECASE,
)
_NO_CLAIM = re.compile(
    r"[?？]|(?<!day)(?<!days)(?<!hour)(?<!hours)(?<!minutes)\s(?:earlier|before)\b|"
    r"\b(?:no|not|never|if|would|can|could|"
    r"says?|said|asks?|asked|to (?:set|add|create|schedule))\b|n['’]t\b|"
    r"没有|冇|未|之前|如果|可以|要求|话|说",
    re.IGNORECASE,
)


_TO_WRITE = re.compile(rf"{_TEXT}|\b(?:write|draft)\b", re.IGNORECASE)


def _says_set(reply: str) -> bool:
    return any(
        _SAYS_SET.search(sentence) and not _NO_CLAIM.search(sentence)
        for sentence in re.split(r"(?<=[.!?。！？])\s*|\n+", _fold(reply))
    )


def made_up(
    asked: str, reply: str, results: Sequence[ToolResult], earlier: Sequence[Message]
) -> bool:
    """Whether *reply* says that a reminder was set in a turn that set none.

    When the user's message *asked* speaks of reminders, the reply may be about
    one from before, as it may when one was set or asked for *earlier* in the chat:
    after a restart nobody knows whether it was. A text that the user wants written
    may speak of one too.
    """
    return (
        _says_set(reply)
        and _REMINDER.search(_fold(asked)) is None
        and _TO_WRITE.search(_fold(asked)) is None
        and not any(r.tool_name.startswith("reminder_") and r.success for r in results)
        and not any(
            (m.name or "").startswith("reminder_")
            or m.role == Role.USER
            and _REMINDER.search(_fold(m.text or ""))
            or m.role == Role.ASSISTANT
            and (_says_set(m.text or "") or _WAS_SET.search(m.text or ""))
            for m in earlier
        )
    )


def told(reply: str, asked: str, *, only_here: bool = False) -> str:
    """*reply* with a plain line that no reminder is set, or none *only_here*."""
    if any(note in reply for note in NOTES):
        return reply
    english, chinese = (
        (_NOT_HERE, _NOT_HERE_CHINESE) if only_here else (_NOT_SET, _NOT_SET_CHINESE)
    )
    note = chinese if has_chinese(asked) else english
    return f"{reply.rstrip()}\n\n{note}"


__all__ = [
    "NOTES",
    "NUDGE",
    "OTHER_TIME",
    "TEXT_NOTE",
    "can_set",
    "from_a_text",
    "is_a_text",
    "made_up",
    "other_time",
    "owed",
    "set_already",
    "told",
    "unset",
    "wrong_time",
]
