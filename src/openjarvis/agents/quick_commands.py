"""Short commands that run a tool straight away, without asking the model.

"pause", "next song", "volume 30", "vc", "note: the wifi code is 1234" or
"remind me to cook dinner at 1630" have exactly one meaning. Sending them
through the local model costs a few seconds and sometimes ends in a reply that
claims the action without calling the tool. These patterns match the whole
message (after dropping "jarvis", "please" and punctuation), so anything longer
or less clear still goes to the model as before.

The tidied message only shows which command it is. What gets stored (a note, a
task, a list entry, a reminder) is taken from the message as it was typed, so
"note: the code is AbC9!" keeps its capitals and its "!". Only a time or the
name of a list that was understood as such is left out.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from openjarvis.agents import chinese_phrases
from openjarvis.core.chinese import has_chinese
from openjarvis.reminders.repeats import split_repeat_request
from openjarvis.reminders.timeparse import (
    TimeParseError,
    mentions_time,
    parse_snooze,
    split_reminder_request,
)


@dataclass(frozen=True, slots=True)
class QuickCommand:
    tool: str
    arguments: dict[str, Any] = field(default_factory=dict)


_LEAD = re.compile(
    r"^(?:(?:hey|ok|okay|yo)\s+)?(?:jarvis|koi)\b[\s,:]*"
    r"|^(?:please|pls|can you|could you|would you)\s+",
    re.IGNORECASE,
)
_TAIL = re.compile(
    r"[\s,]+(?:please|pls|thanks|thank you|cheers|jarvis|now|for me)$", re.IGNORECASE
)
# The end of a song's name can be "now" or "thank you", so those only go after
# a comma: "lyrics to don't stop me now", but "lyrics to yellow, thanks".
_TITLE_TAIL = re.compile(
    r"[\s,]+(?:please|pls|jarvis|for me)$|,\s*(?:thanks|thank you|cheers|now)$",
    re.IGNORECASE,
)


def normalise(text: str, tail: Optional[re.Pattern[str]] = _TAIL) -> str:
    """Lower case, no wake word, politeness or end punctuation.

    This is for telling which command a message is. It drops and changes
    words, so nothing that is kept for the user may be taken from it.
    """
    text = (text or "").strip().lower().replace("\u2019", "'")
    text = re.sub(r"[.!?]+$", "", text).strip()
    for _ in range(3):
        before = text
        text = _LEAD.sub("", text).strip(" ,")
        if tail is not None:
            text = tail.sub("", text).strip(" ,")
        text = re.sub(r"[.!?]+$", "", text).strip()
        if text == before:
            break
    return re.sub(r"\s+", " ", text)


def _as_typed(text: str) -> str:
    """*text* without the wake word and "please" before the command.

    Everything after that stays exactly as it was typed.
    """
    text = (text or "").strip()
    for _ in range(3):
        shorter = _LEAD.sub("", text).lstrip(" ,")
        if shorter == text:
            break
        text = shorter
    return text


def _media(action: str) -> Callable[[re.Match[str]], QuickCommand]:
    return lambda _m: QuickCommand("media_control", {"action": action})


def _snooze(m: re.Match[str]) -> Optional[QuickCommand]:
    when = m.group("when") or "10 minutes"
    try:
        parse_snooze(when)
    except TimeParseError:
        return None
    return QuickCommand(
        "reminder_set",
        {
            "text": m.group("number") or m.group("which") or "last",
            "when": when,
            "snooze": True,
        },
    )


def _set_volume(m: re.Match[str]) -> Optional[QuickCommand]:
    level = int(m.group("level"))
    if level > 100:
        return None
    return QuickCommand("media_control", {"action": "set_volume", "level": level})


def _lyrics(action: str) -> Callable[[re.Match[str]], QuickCommand]:
    return lambda _m: QuickCommand("lyrics", {"action": action})


# The list that "note: ..." adds to.
_NOTES_LIST = "notes"

_AMOUNT_WORDS = {
    "half a": 0.5,
    "a half": 0.5,
    "half": 0.5,
    "a": 1.0,
    "one": 1.0,
    "two": 2.0,
}


#: What someone means by the song that is on, rather than a title.
_THIS_SONG = re.compile(
    r"^(?:it|this(?:\s+one)?|that|(?:(?:this|that|the)\s+)?(?:current\s+)?"
    r"(?:song|track|music)(?:\s+(?:that'?s\s+|that\s+is\s+)?(?:on|playing)(?:\s+now)?)?"
    r"|what'?s\s+(?:on|playing)(?:\s+now)?)$"
)
#: Lyrics to be written or explained, which is the model's work.
_NOT_A_TITLE = re.compile(
    r"^(?:an?|my|our|your|some|all|every|any)\s.*\b(?:songs?|tracks?|tunes?|raps?|poems?"
    r"|verses?|jingles?)\b|\babout\b|\btranslat|\bexplain|\bmean(?:s|ing)?\b"
    r"|\band\s+(?:then\s+)?(?:tell|say|write|give|show|play|put)\b"
)


def _lyrics_of(m: re.Match[str]) -> Optional[QuickCommand]:
    """'lyrics to yellow by coldplay'."""
    song = m.group("song").strip(" \"'")
    if _THIS_SONG.match(song) or _THIS_SONG.match(normalise(song)):
        return QuickCommand("lyrics", {"action": "full"})
    if not song or _NOT_A_TITLE.search(song):
        return None
    return QuickCommand("lyrics", {"action": "find", "title": song})


def _lyrics_timing(m: re.Match[str]) -> Optional[QuickCommand]:
    """'lyrics are late', 'lyrics are 2 seconds early', 'half a second late'."""
    groups = m.groupdict()
    amount = groups.get("n") or groups.get("n2")
    if amount is None:
        seconds = 0.5
    elif amount in _AMOUNT_WORDS:
        seconds = _AMOUNT_WORDS[amount]
    else:
        seconds = float(amount)
    if not 0 < seconds <= 10:
        return None
    late = m.group("dir") in ("late", "behind", "slow", "delayed", "lagging")
    # Late lyrics have to show earlier.
    action = "earlier" if late else "later"
    return QuickCommand("lyrics", {"action": action, "seconds": seconds})


_LYRICS = r"(?:the\s+)?(?:lyrics?|subtitles)"
_FOR_SONG = r"(?:\s+for\s+(?:this|the|that)\s+(?:song|track))?"
_SECONDS = (
    r"(?P<n>\d+(?:\.\d+)?|half a|a half|half|a|one|two)\s*"
    r"(?:s|sec|secs|second|seconds)"
)
_LATE_EARLY = r"(?P<dir>late|behind|slow|delayed|lagging|early|ahead|fast)"

_MUSIC = r"(?:the\s+)?(?:music|song|track|video|playback|audio|it|this(?:\s+song)?)"
_PATTERNS: list[
    tuple[re.Pattern[str], Callable[[re.Match[str]], Optional[QuickCommand]]]
] = [
    # Bare "stop" and "continue" are left to the model: in a chat they can
    # mean "stop that" or "continue your answer".
    (
        re.compile(
            rf"^pause(?:\s+{_MUSIC})?$|^stop playing$"
            r"|^stop\s+(?:the\s+)?(?:music|song|track|video|playback|audio|it)$"
        ),
        _media("pause"),
    ),
    (
        re.compile(
            rf"^(?:resume|unpause)(?:\s+{_MUSIC})?$|^play$"
            r"|^(?:keep|continue) playing$|^continue\s+(?:the\s+)?(?:music|song)$"
        ),
        _media("play"),
    ),
    (
        re.compile(
            r"^(?:next|skip)(?:\s+(?:this|the|that))?(?:\s+(?:song|track|one|video|it))?$"
            r"|^(?:play\s+)?(?:the\s+)?next\s+(?:song|track|one)$"
            r"|^change\s+(?:the\s+)?(?:song|track)$"
        ),
        _media("next"),
    ),
    (
        re.compile(
            r"^(?:previous|prev)(?:\s+(?:song|track|one))?$|^last\s+(?:song|track)$"
            r"|^(?:play\s+)?(?:the\s+)?previous\s+(?:song|track|one)$"
            r"|^go\s+back\s+(?:a|one)\s+(?:song|track)$"
        ),
        _media("previous"),
    ),
    (
        re.compile(
            r"^what(?:'s| is)\s+(?:this\s+)?(?:song|playing|this)(?:\s+now)?$"
            r"|^what\s+(?:song|track)\s+is\s+(?:this|playing|that)(?:\s+now)?$"
            r"|^(?:which|what)\s+song\s+is\s+(?:this|that)$|^now playing$"
            r"|^what(?:'s| is)\s+the\s+(?:name\s+of\s+(?:this|the)\s+)?song"
            r"(?:\s+called)?$"
            r"|^who(?:'s|s| is)?\s+(?:sings|singing)\s+(?:this|that|it)(?:\s+song)?$"
            r"|^who(?:'s|s| is)\s+this(?:\s+song)?\s+by$"
        ),
        _media("status"),
    ),
    (
        re.compile(
            r"^mute(?:\s+(?:the\s+)?(?:pc|computer|sound|volume|audio|it|everything))?$"
        ),
        _media("mute"),
    ),
    (
        re.compile(
            r"^unmute(?:\s+(?:the\s+)?(?:pc|computer|sound|volume|audio|it|everything))?$"
        ),
        _media("unmute"),
    ),
    (
        re.compile(
            r"^(?:volume\s+up|louder|turn\s+(?:it|the\s+volume|the\s+music)\s+up"
            r"|turn\s+up\s+(?:the\s+)?(?:volume|music|sound)|(?:increase|raise)\s+(?:the\s+)?volume)$"
        ),
        _media("volume_up"),
    ),
    (
        re.compile(
            r"^(?:volume\s+down|quieter|softer|turn\s+(?:it|the\s+volume|the\s+music)\s+down"
            r"|turn\s+down\s+(?:the\s+)?(?:volume|music|sound)"
            r"|(?:decrease|lower|reduce)\s+(?:the\s+)?volume)$"
        ),
        _media("volume_down"),
    ),
    (
        re.compile(
            r"^(?:(?:set|change|put|turn)\s+(?:the\s+)?)?(?:pc\s+)?volume\s+(?:to\s+|at\s+)?"
            r"(?P<level>\d{1,3})(?:\s*%|\s+percent)?$"
        ),
        _set_volume,
    ),
    (
        re.compile(
            r"^(?:vc|voice\s*clip|(?:start|open|launch|run)\s+(?:the\s+)?(?:vc|voice\s*clip))$"
            # Typos of "vc", only when they are the whole message.
            r"|^(?:vs|sv|cv)$"
            # Cannot find the QR code: start_voice_clip brings its window to the front.
            r"|^(?:where(?:'s|\s+is|\s+the\s+\w+\s+is)"
            r"|(?:i\s+)?(?:can'?t|cannot|don'?t)\s+(?:see|find))"
            r"\s+(?:the\s+|that\s+|your\s+|its\s+)?(?:vc\s+|voice\s*clip\s+)?qr(?:\s*code)?$"
        ),
        lambda _m: QuickCommand("start_voice_clip"),
    ),
    (
        re.compile(r"^(?:stop|close|quit|end|kill)\s+(?:the\s+)?(?:vc|voice\s*clip)$"),
        lambda _m: QuickCommand("stop_voice_clip"),
    ),
    # Lyrics under the buddy: on, off, timing and wrong lyrics never need the model.
    (
        re.compile(
            rf"^(?:hide|turn\s+off|switch\s+off|disable|stop\s+showing|close)\s+{_LYRICS}$"
            rf"|^{_LYRICS}\s+off$|^no\s+(?:more\s+)?lyrics$"
        ),
        _lyrics("hide"),
    ),
    (
        re.compile(
            r"^(?:show|give|display|open)(?:\s+me)?\s+(?:the\s+)?(?:full|whole|complete|all(?:\s+the)?)"
            r"\s+lyrics$|^(?:full|whole)\s+lyrics$"
        ),
        _lyrics("full"),
    ),
    (
        re.compile(
            rf"^(?:show|turn\s+on|switch\s+on|enable|bring\s+back)\s+{_LYRICS}$|^{_LYRICS}\s+on$"
        ),
        _lyrics("show"),
    ),
    (
        re.compile(
            rf"^{_LYRICS}\s+(?:are|is|run|runs|seem|seem\s+to\s+be|look)\s+"
            rf"(?:a\s+bit\s+|slightly\s+|a\s+little\s+)?(?:(?:by\s+)?{_SECONDS}\s+)?{_LATE_EARLY}"
            rf"(?:\s+by\s+{_SECONDS.replace('?P<n>', '?P<n2>')})?$"
        ),
        _lyrics_timing,
    ),
    (
        re.compile(
            rf"^(?:(?:these|those|that|this)\s+(?:are|is)\s+(?:the\s+)?)?wrong\s+lyrics{_FOR_SONG}$"
            rf"|^{_LYRICS}\s+(?:are|is)\s+wrong{_FOR_SONG}$|^(?:try\s+)?(?:other|different)\s+lyrics$"
            rf"|^(?:these|those|they|that|this|{_LYRICS})\s+(?:aren'?t|are\s+not|isn'?t|is\s+not)"
            rf"\s+(?:even\s+)?(?:the\s+)?(?:right|correct)\s+lyrics{_FOR_SONG}$"
        ),
        _lyrics("wrong"),
    ),
    (
        re.compile(
            r"^(?:(?:show|find|get|give|look\s+up|search\s+for|what\s+are|what're)\s+"
            r"(?:me\s+)?)?(?:the\s+)?(?:full\s+|whole\s+)?lyrics\s+(?:to|of|for)\s+"
            r"(?P<song>.+)$"
        ),
        _lyrics_of,
    ),
    (
        re.compile(
            r"^(?:(?:list|show)(?:\s+me)?\s+)?(?:all\s+)?(?:my\s+)?reminders$"
            r"|^what\s+reminders\s+do\s+i\s+have$|^any\s+reminders$"
        ),
        lambda _m: QuickCommand("reminder_list"),
    ),
    # What "note: ..." has put away; see _jot.
    (
        re.compile(r"^(?:show|list)(?:\s+me)?\s+(?:my|the)\s+notes$"),
        lambda _m: QuickCommand("quick_list_show", {"list": _NOTES_LIST}),
    ),
    # "snooze", "snooze it for an hour", "snooze the dinner reminder until 5pm"
    (
        re.compile(
            r"^(?:snooze|remind\s+me\s+(?=again\b))"
            r"(?:\s*(?:(?:(?:the|my|this|that)\s+)?"
            r"(?:(?P<which>(?!for\b|until\b|till\b|in\b)[^,]{1,60}?)\s+)?"
            r"reminder(?:\s+#?(?P<number>\d+)(?=$|\s+(?:for|until|till|in)\b))?"
            r"|again|it|this|that)\b)?"
            r"(?:\s*(?P<when>\S.*))?$"
        ),
        _snooze,
    ),
]


# The patterns below read the message as it was typed (see _as_typed), so that
# what they find can be stored without a word or a mark changed.
_APOSTROPHE = "['\u2019]"
# "todo: buy milk", "reminder: call mum at 5pm", "make a note to buy milk".
_JOT_TASK = re.compile(
    r"^(?:(?P<todo>to-?\s?do|task)\s*:"
    rf"|(?P<remind>reminder\s*:|do(?:n{_APOSTROPHE}t|\s+not)\s+let\s+me\s+forget\s+to\b)"
    r"|(?:make\s+a\s+)?note\s+to\s+self\s*:?\s+to\b"
    r"|make\s+a\s+note\s+to\b(?!\s+self))"
    r"\s*(?P<task>\S.*)$",
    re.IGNORECASE,
)
# "note: the wifi code is 1234". Without the colon it can be a request to write notes.
_JOT_NOTE = re.compile(
    r"^(?:(?:make\s+a\s+)?note(?:\s+to\s+self|\s+down)?|jot(?:\s+(?:this\s+)?down)?)\s*:"
    r"\s*(?P<note>\S.*)$",
    re.IGNORECASE,
)
# What may follow the name of the list: said to Jarvis, so not part of the entry.
_AFTER_LIST = (
    r"(?:,?\s+(?:for\s+me|(?:would|will|could|can)\s+you|please|pls|thanks"
    r"|thank\s+you|cheers|now|jarvis|koi))*[\s.!?]*$"
)
_ADD_TO_LIST = re.compile(
    r"^(?:add|put|pop|stick)\s+(?P<item>[^,:;]{1,80}?)\s+(?:to|on|onto)\s+"
    r"(?:my|the|our)\s+"
    rf"(?:(?P<list>[a-z](?:[a-z -]|{_APOSTROPHE}){{1,30}}?)\s+list"
    rf"|(?P<tasks>tasks|to-?\s?dos?)){_AFTER_LIST}",
    re.IGNORECASE,
)
# "add it to ..." and "add milk and eggs to ..." need the model.
_NOT_ONE_ITEM = re.compile(
    r"\b(?:and|it|this|that|these|those|them|something|everything|all|items?|entry)\b",
    re.IGNORECASE,
)


def _says_something(words: str) -> bool:
    """Whether *words* hold more than marks: "note: ?" notes nothing down."""
    return re.search(r"\w", words) is not None


def _jot(typed: str) -> Optional[QuickCommand]:
    """Something to note down, with a reminder if it ends with a time.

    *typed* is the message as it was written, and what is noted down is a part
    of it with nothing changed. Whatever mentions a time that is not plainly
    when to remind the user goes to the model, so that no time is lost in a
    list without anyone noticing.
    """
    task = _JOT_TASK.match(typed)
    if task:
        words = task.group("task").strip()
        if not _says_something(words):
            return None
        if mentions_time(words):
            if task.group("todo") and re.search(r"\bby\b", words, re.IGNORECASE):
                return None  # A deadline of a task, which is not when to remind them.
            return _set_reminder(f"remind me to {words}")
        if task.group("remind"):
            return None  # They expect to be reminded, so the model asks when.
        return QuickCommand("quick_list_add", {"title": words})
    note = _JOT_NOTE.match(typed)
    if note:
        words = note.group("note").strip()
        if _says_something(words) and not mentions_time(words):
            return QuickCommand("quick_list_add", {"title": words, "list": _NOTES_LIST})
        return None
    add = _ADD_TO_LIST.match(typed)
    if add:
        item = add.group("item").strip()
        name = " ".join((add.group("list") or "").lower().split())
        name = name.replace("\u2019", "'")
        if name == "play" or not _says_something(item):
            return None
        if not mentions_time(item) and not _NOT_ONE_ITEM.search(item):
            arguments = {"title": item}
            if name:
                arguments["list"] = f"{name} list"
            return QuickCommand("quick_list_add", arguments)
    return None


def _match_chinese(text: str) -> Optional[QuickCommand]:
    """The tool call for a short command in Chinese, such as 暫停 or 下一首."""
    command = chinese_phrases.match_command(text)
    if command is not None:
        return QuickCommand(*command)
    target = chinese_phrases.match_open(text)
    if target and _names_something_exactly(target):
        return QuickCommand("open_on_pc", {"target": target})
    return None


def _set_reminder(typed: str) -> Optional[QuickCommand]:
    """The reminder that *typed* asks for, with the task as it was written."""
    request = split_reminder_request(typed)
    if request is not None:
        task, _due, when = request
        return QuickCommand("reminder_set", {"text": task, "when": _time_words(when)})
    repeat = split_repeat_request(typed)
    if repeat is not None:
        # The tool explains a repeat it cannot set. Left to the model, one that
        # was refused could be tried again as a single reminder.
        return QuickCommand("reminder_set", {"text": repeat[0], "when": repeat[1]})
    return None


def _time_words(when: str) -> str:
    """A time that was read, in the plain form the reminder tool is given."""
    return " ".join(when.lower().replace("\u2019", "'").split())


def match_quick_command(text: str) -> Optional[QuickCommand]:
    """The tool call that *text* stands for, or None to ask the model."""
    if not text or len(text) > 200 or "\n" in text.strip():
        return None
    phrase = normalise(text)
    if not phrase:
        return None
    in_chinese = _match_chinese(text) if has_chinese(text) else None
    if in_chinese is not None:
        return in_chinese
    for pattern, build in _PATTERNS:
        if build is _lyrics_of:
            # A song's name is not tidied like a command: see _TITLE_TAIL.
            m = pattern.match(normalise(text, _TITLE_TAIL))
            m = m or pattern.match(normalise(text, None))
        else:
            m = pattern.match(phrase)
        if m:
            return build(m)
    typed = _as_typed(text)
    noted = _set_reminder(typed) or _jot(typed)
    if noted is not None:
        return noted
    opened = _OPEN_RE.match(phrase)
    if opened and _names_something_exactly(opened.group("target")):
        return QuickCommand("open_on_pc", {"target": opened.group("target")})
    return None


# Questions about the words being sung ("what does this line mean", "what's
# the next line", "what did she just sing") still need the model to answer,
# but it needs the lyrics in front of it: left to itself, the local model
# often asks which song is playing instead of calling the lyrics tool.
_LYRICS_QUESTION = re.compile(
    r"\b(?:this|that|current|next|previous|last|first)\s+(?:line|lyric|lyrics|verse|chorus)\b"
    r"|\bwhat(?:'s|\s+(?:is|are|was|were|did|does|do))\s+(?:she|he|they|the\s+singer)\s+(?:just\s+)?"
    r"(?:sing|singing|sang|say|saying|said)\b"
)
# A line of code or a pasted quote is about that text, not the song playing.
_NOT_LYRICS = re.compile(r"[`=(){}\[\]<>]|:\s*\S|\bcode\b|\bfile\b|\bpoem\b|\bessay\b")


def match_lyrics_question(text: str) -> Optional[QuickCommand]:
    """The lyrics to fetch before the model answers *text*, or None."""
    if not text or len(text) > 120 or "\n" in text.strip():
        return None
    phrase = normalise(text)
    if not phrase or len(phrase.split()) > 12 or _NOT_LYRICS.search(phrase):
        return None
    if match_quick_command(text) is not None:
        return None
    if _LYRICS_QUESTION.search(phrase):
        return QuickCommand("lyrics", {"action": "current"})
    return None


# A whole message that only acknowledges something: "ok", "got it", "thanks".
# With no question from Jarvis before it, the local model reads a bare "ok" as
# the start of a chat and greets the user; a reminder shown in Koi's bubble,
# for one, is not part of the chat the model sees.
_THANKS = (
    r"(?:thanks|thank\s+you|thx|ty|cheers)"
    r"(?:\s+(?:so\s+much|very\s+much|a\s+lot|again))?"
)
_OK = (
    r"o+k+a*y*|okie|okey|k+|alright|all\s+right|got\s+it|gotcha|noted"
    r"|understood|cool|sure|fine"
)
_ACK_PART = rf"(?:{_OK}|{_THANKS})"
_ACK = re.compile(
    rf"^(?:(?:oh|ah+|right|yeah|yep|yup|great|perfect|nice)\s+)?"
    rf"{_ACK_PART}(?:\s+{_ACK_PART}){{0,2}}$"
)
_THANKED = re.compile(rf"\b{_THANKS}\b")
# "ok jarvis" on its own calls Jarvis rather than acknowledging anything.
_WAKE = re.compile(r"^(?:hey|ok|okay|yo)\s+(?:jarvis|koi)$")
# Jarvis's last message asked or offered something, so "ok" answers it
# ("yes, do it") and the model has to act on it.
_ASKED = re.compile(
    r"\?|\b(?:let me know|if you(?:'d|\s+would)?\s+(?:like|want)|want me to"
    r"|shall i|should i|would you like|do you want|just say|say the word)\b",
    re.IGNORECASE,
)
# A closing line such as "Anything else I can help you with?" or "Let me know
# if you need anything else!" offers nothing in particular, so an "ok" after
# it only acknowledges. It has to start a sentence: "... or anything else?"
# belongs to the offer before it. Words after "anything else" never include
# "or", which would bring in a second choice.
_ELSE_WORDS = r"(?:\s+(?!or\b)[\w']+){0,8}"
_CLOSER = re.compile(
    r"(?:^|(?<=[.!?:;)\]*\n])\s*|\s+(?=[A-Z]))(?i:"
    r"(?:(?:is|was)\s+there\s+(?:anything|something)"
    r"|(?:(?:(?:do|would)\s+you\s+)?(?:need|want|like)\s+"
    r"|(?:can|could|may)\s+i\s+(?:help(?:\s+you)?\s+with|do)\s+)?anything)"
    rf"\s+else{_ELSE_WORDS}\s*[?.!]+"
    r"|(?:what|how)\s+else\s+(?:can|could|may)\s+i\s+"
    r"(?:help(?:\s+you)?(?:\s+with)?|do(?:\s+for\s+you)?)(?:\s+today)?\s*[?.!]+"
    r"|(?:just\s+|please\s+|feel\s+free\s+to\s+)?(?:let\s+me\s+know|ask|shout)\s+if\s+"
    r"(?:you\s+(?:need|want|have)|there(?:'s|\s+is))\s+(?:anything|something)"
    rf"(?:\s+else)?{_ELSE_WORDS}\s*[?.!]*"
    r")\s*$"
)


def _asked_something(reply: str) -> bool:
    """Whether *reply* ends by asking or offering something "ok" could accept."""
    reply = reply.replace("’", "'").strip()
    for _ in range(3):
        trimmed = _CLOSER.sub("", reply).rstrip()
        if trimmed == reply:
            break
        reply = trimmed
    # A question in Chinese ends in a full-width mark, or has none at all.
    return bool(_ASKED.search(reply)) or chinese_phrases.asks(reply)


def match_acknowledgement(text: str, last_reply: str = "") -> Optional[str]:
    """The short reply to a message that only says "ok" or "thanks", or None.

    *last_reply* is Jarvis's previous message in the chat, if any. None when it
    asked or offered something, since "ok" then answers it. A closing "Anything
    else?" does not count.
    """
    if not text or len(text) > 60 or "\n" in text.strip():
        return None
    if last_reply and _asked_something(last_reply):
        return None
    if has_chinese(text):
        return chinese_phrases.acknowledgement(text, last_reply)
    phrase = text.strip().lower().replace("’", "'")
    phrase = re.sub(r"\s+", " ", re.sub(r"[.!,]+", " ", phrase)).strip()
    if _WAKE.match(phrase):
        return None
    phrase = re.sub(r"\s+", " ", re.sub(r"\b(?:jarvis|koi)\b", " ", phrase)).strip()
    if not _ACK.match(phrase):
        return None
    return "You're welcome." if _THANKED.search(phrase) else "OK."


# "open spotify", "launch vs code", "open my downloads". Only exact names are
# quick; "open a claude session" or "open the NLP slides" go to the model.
_OPEN_RE = re.compile(r"^(?:open|launch)\s+(?P<target>[\w .&+'-]{2,60})$")


def _names_something_exactly(target: str) -> bool:
    try:
        from openjarvis.tools.open_on_pc import Opener

        return Opener().resolve_exact(target) is not None
    except Exception:  # noqa: BLE001 - never block a normal reply
        return False


_CODING_MODEL = re.compile(r"\b(opus|sonnet|haiku|fable)\b")
_EFFORT_LEVEL = r"(low|medium|high|extra[\s-]?high|xhigh|max(?:imum)?)"
_CODING_EFFORT = re.compile(
    rf"\b{_EFFORT_LEVEL}\s+effort\b|\beffort\s*(?:of|at|to|level|:|=)?\s*{_EFFORT_LEVEL}\b"
)


def _keep_chinese_name(arguments: str, request: str) -> str:
    """Put back the Chinese name of a file or folder that the model translated.

    An app or a site can go by either name, but nothing on the PC is called
    "thesis outline" when the user wrote 論文大綱.
    """
    wanted = chinese_phrases.match_open(request)
    if not wanted or not chinese_phrases.names_a_file(wanted):
        return arguments
    try:
        args = json.loads(arguments or "{}")
    except (TypeError, ValueError):
        return arguments
    if not isinstance(args, dict) or has_chinese(str(args.get("target") or "")):
        return arguments
    return json.dumps({**args, "target": wanted}, ensure_ascii=False)


def complete_arguments(tool: str, arguments: str, request: str) -> str:
    """Add settings the request names outright but the tool call left out.

    The local model sometimes drops "model opus with high effort" from a
    ``start_coding_session`` call while writing the task. Values it did set
    are kept; only a missing model or effort is filled, and only when the
    request names exactly one. The name of a file or folder to open is kept in
    Chinese if it was asked for so.
    """
    if tool == "open_on_pc" and has_chinese(request):
        return _keep_chinese_name(arguments, request)
    if tool != "start_coding_session" or not request:
        return arguments
    try:
        args = json.loads(arguments or "{}")
    except (TypeError, ValueError):
        return arguments
    if not isinstance(args, dict):
        return arguments
    text = request.lower()
    added: dict[str, str] = {}
    if not args.get("model"):
        models = set(_CODING_MODEL.findall(text))
        if len(models) == 1:
            added["model"] = models.pop()
    if not args.get("effort"):
        efforts = {_effort_value(a or b) for a, b in _CODING_EFFORT.findall(text)}
        if len(efforts) == 1:
            added["effort"] = efforts.pop()
    if not added:
        return arguments
    return json.dumps({**args, **added})


def _effort_value(word: str) -> str:
    word = re.sub(r"[\s-]", "", word)
    return {"extrahigh": "xhigh", "maximum": "max"}.get(word, word)


__all__ = [
    "QuickCommand",
    "complete_arguments",
    "match_acknowledgement",
    "match_quick_command",
    "normalise",
]
