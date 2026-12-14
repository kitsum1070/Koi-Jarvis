"""Short commands that run a tool straight away, without asking the model.

"pause", "next song", "volume 30", "vc" or "remind me to cook dinner at
1630" have exactly one meaning. Sending them through the local model costs a
few seconds and sometimes ends in a reply that claims the action without
calling the tool. These patterns match the whole message (after dropping
"jarvis", "please" and punctuation), so anything longer or less clear still
goes to the model as before.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from openjarvis.reminders.timeparse import split_reminder_request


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


def normalise(text: str) -> str:
    """Lower case, no wake word, politeness or end punctuation."""
    text = (text or "").strip().lower().replace("’", "'")
    text = re.sub(r"[.!?]+$", "", text).strip()
    for _ in range(3):
        before = text
        text = _LEAD.sub("", text).strip(" ,")
        text = _TAIL.sub("", text).strip(" ,")
        text = re.sub(r"[.!?]+$", "", text).strip()
        if text == before:
            break
    return re.sub(r"\s+", " ", text)


def _media(action: str) -> Callable[[re.Match[str]], QuickCommand]:
    return lambda _m: QuickCommand("media_control", {"action": action})


def _set_volume(m: re.Match[str]) -> Optional[QuickCommand]:
    level = int(m.group("level"))
    if level > 100:
        return None
    return QuickCommand("media_control", {"action": "set_volume", "level": level})


def _lyrics(action: str) -> Callable[[re.Match[str]], QuickCommand]:
    return lambda _m: QuickCommand("lyrics", {"action": action})


_AMOUNT_WORDS = {
    "half a": 0.5,
    "a half": 0.5,
    "half": 0.5,
    "a": 1.0,
    "one": 1.0,
    "two": 2.0,
}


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
            r"^(?:(?:list|show)(?:\s+me)?\s+)?(?:all\s+)?(?:my\s+)?reminders$"
            r"|^what\s+reminders\s+do\s+i\s+have$|^any\s+reminders$"
        ),
        lambda _m: QuickCommand("reminder_list"),
    ),
]


def match_quick_command(text: str) -> Optional[QuickCommand]:
    """The tool call that *text* stands for, or None to ask the model."""
    if not text or len(text) > 200 or "\n" in text.strip():
        return None
    phrase = normalise(text)
    if not phrase:
        return None
    for pattern, build in _PATTERNS:
        m = pattern.match(phrase)
        if m:
            return build(m)
    request = split_reminder_request(phrase)
    if request is not None:
        task, _due, when = request
        # Keep the user's casing for the reminder text.
        original = _original_case(text, task)
        return QuickCommand("reminder_set", {"text": original, "when": when})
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
    return bool(_ASKED.search(reply))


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


def _original_case(text: str, task: str) -> str:
    idx = text.lower().find(task.lower())
    return text[idx : idx + len(task)] if idx >= 0 else task


_CODING_MODEL = re.compile(r"\b(opus|sonnet|haiku|fable)\b")
_EFFORT_LEVEL = r"(low|medium|high|extra[\s-]?high|xhigh|max(?:imum)?)"
_CODING_EFFORT = re.compile(
    rf"\b{_EFFORT_LEVEL}\s+effort\b|\beffort\s*(?:of|at|to|level|:|=)?\s*{_EFFORT_LEVEL}\b"
)


def complete_arguments(tool: str, arguments: str, request: str) -> str:
    """Add settings the request names outright but the tool call left out.

    The local model sometimes drops "model opus with high effort" from a
    ``start_coding_session`` call while writing the task. Values it did set
    are kept; only a missing model or effort is filled, and only when the
    request names exactly one.
    """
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
