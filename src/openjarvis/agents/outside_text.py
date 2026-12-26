"""Tell the user's own words from words that Jarvis only read.

A file, a web page, a mail, a search result or a stored document can say "set a
reminder" or "open this address" in so many words, and a small model sometimes
does it, or says that it did. The orchestrator therefore keeps track of whether
such text was read, and after that it adds, saves, sends, opens or starts
something only if the user's own message asks for it. This module holds what
that needs to know: which tools bring outside text in, which addresses may be
opened, and which sentences of a reply say that Jarvis changed something.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator, Sequence
from typing import Any
from urllib.parse import unquote

from openjarvis.agents import chinese_phrases, tool_requests
from openjarvis.core.chinese import has_chinese
from openjarvis.core.types import Message, Role
from openjarvis.tools._stubs import ToolSpec

KEEPING_CAPABILITIES = {"memory:write", "file:write", "channel:send"}
ACTING_CAPABILITIES = {"code:execute", "system:admin"}
# Many tools declare no capability, so those that matter here are named. A tool
# that is in none of these sets and declares nothing is taken to read text from
# outside, and also to be able to change something: the careful reading of both.
_KEEPING_TOOLS = {
    "memory_store",
    "memory_manage",
    "memory_index",
    "user_profile_manage",
    "skill_manage",
    "add_url_to_startpage",
    "channel_send",
    "igdigest_remove",
    "igdigest_rate",
    "igdigest_mark_watched",
    "igdigest_undo_remove",
    "record_decision",
    "record_metric",
    "queue_action",
}
_ACTING_TOOLS = {
    "code_interpreter",
    "code_interpreter_docker",
    "repl",
    "browser_click",
    "execute_pending_actions",
    "igdigest_run_daily",
}
_READING_TOOLS = {
    "file_read",
    "web_search",
    "memory_search",
    "memory_retrieve",
    "knowledge_search",
    "knowledge_sql",
    "retrieval",
    "scan_chunks",
    "calendar_search",
    "calendar_upcoming",
    "channel_list",
    "channel_status",
    "digest_collect",
    "igdigest_list",
    "browser_extract",
    "browser_screenshot",
}
# Results that hold only what the user or Jarvis put there, plain figures, or no
# more of the outside than a title ("Now playing: ...").
_OWN_RESULTS = {
    "think",
    "calculator",
    "reminder_list",
    "quick_list_show",
    "weather",
    "get_weather",
    "play_background_music",
    "add_url_to_startpage",
}


def sends(spec: ToolSpec) -> bool:
    """Whether *spec* sends a message to somebody."""
    return "channel:send" in spec.required_capabilities or spec.name == "channel_send"


def keeps(spec: ToolSpec) -> bool:
    """Whether *spec* leaves something behind or sends it to somebody."""
    needs = set(spec.required_capabilities)
    return bool(needs & KEEPING_CAPABILITIES) or spec.name in _KEEPING_TOOLS


def acts(spec: ToolSpec) -> bool:
    """Whether *spec* opens, starts or runs something on the PC."""
    needs = set(spec.required_capabilities)
    return bool(needs & ACTING_CAPABILITIES) or spec.name in _ACTING_TOOLS


def _only_reads(spec: ToolSpec) -> bool:
    return spec.name in _READING_TOOLS or spec.name in _OWN_RESULTS


def reads_outside(spec: ToolSpec) -> bool:
    """Whether a result of *spec* can hold words that somebody else wrote."""
    if spec.name in _OWN_RESULTS:
        return False
    needs = set(spec.required_capabilities)
    if needs - KEEPING_CAPABILITIES - ACTING_CAPABILITIES:
        return True
    return not (needs or spec.name in _KEEPING_TOOLS | _ACTING_TOOLS)


def may_change(spec: ToolSpec) -> bool:
    """Whether a reply may rightly say that something was done after *spec* ran."""
    if keeps(spec) or acts(spec):
        return True
    return not (spec.required_capabilities or _only_reads(spec))


# ----------------------------------------------------------------------------
# Addresses
# ----------------------------------------------------------------------------

_ADDRESS_RE = re.compile(r"(?:https?://|www\.)[^\s\"'<>]+", re.IGNORECASE)
# "bbc.co.uk/news/articles/abc" with nothing else, which web_search opens too.
_BARE_ADDRESS_RE = re.compile(r"(?:[a-z0-9-]+\.)+[a-z]{2,}/\S+", re.IGNORECASE)
_SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+|(?<=[。！？])|\n+")


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _arguments(arguments: str) -> dict[str, Any]:
    try:
        parsed = json.loads(arguments or "{}")
    except (TypeError, ValueError):
        return {"": arguments or ""}
    return parsed if isinstance(parsed, dict) else {"": parsed}


def _plain(address: str) -> str:
    """*address* as it is compared: no scheme, "www." or final slash."""
    address = unquote(address).lower().rstrip(".,;:!?)]}>\"'")
    return re.sub(r"^(?:https?://)?(?:www\.)?", "", address).rstrip("/")


# Parts of an address that say nothing about the user.
_ADDRESS_WORDS = frozenset(
    "www com org net edu gov co uk io app html htm php index home search results "
    "query q watch v mail inbox maps place dir news web site page login".split()
)
_ENDINGS = frozenset("com org net edu gov ac co uk io app".split())


def _from_own_words(address: str, asked: str) -> bool:
    """Whether *address* is made of nothing but words the user *asked* with.

    "Open YouTube and search for lofi" gives no address, and
    youtube.com/results?search_query=lofi has no room for anything else of the
    user's: the site is named by their words, and every other part is a word
    they said or a part most addresses have. Every part is checked, however
    short, because a few letters at a time can spell out a name too.
    """
    words = set(re.findall(r"[a-z0-9]+(?:'[a-z]+)?", asked.lower()))
    site, _, rest = _plain(address).partition("/")
    labels = site.split(".")
    while len(labels) > 1 and labels[-1] in _ENDINGS:
        labels.pop()
    names = re.findall(r"[a-z0-9]+", " ".join(labels))
    return (
        bool(names)
        and all(name in words for name in names)
        and all(
            part in words or part in _ADDRESS_WORDS
            for part in re.findall(r"[a-z0-9]+", rest)
        )
    )


def made_up_address(arguments: str, written: Sequence[str], asked: str = "") -> str:
    """An address in a call's *arguments* that stands nowhere in *written*, or "".

    A page can ask for an address to be opened with the user's notes put in it,
    which would hand them to whoever runs that site. An address the user gave, or
    one that is in what was read just as it is, cannot carry anything of the
    user's, so those are the ones that may be opened, and so is one that is
    made only of words the user *asked* with.
    """
    known = unquote("\n".join(written)).lower()
    for value in _strings(_arguments(arguments)):
        found = _ADDRESS_RE.findall(value)
        if not found and _BARE_ADDRESS_RE.fullmatch(value.strip()):
            found = [value.strip()]
        for address in found:
            if _plain(address) not in known and not _from_own_words(address, asked):
                return address
    return ""


# The actions of tools that can change something which only look at it.
_LOOKING_ACTIONS = {
    "media_control": {"status"},
    "memory_manage": {"read"},
    "user_profile_manage": {"read"},
    "skill_manage": {"list", "load"},
}


def only_looks(tool: str, arguments: str) -> bool:
    """Whether a call to a tool that can change something only reads its state."""
    action = _arguments(arguments).get("action")
    return isinstance(action, str) and action.lower() in _LOOKING_ACTIONS.get(tool, ())


def holds_passages(messages: Sequence[Message]) -> bool:
    """Whether passages from the user's stored files were put in the prompt.

    Chat adds the closest ones to most messages. They are words from files, like
    what ``memory_search`` returns, only without a tool call.
    """
    from openjarvis.tools.storage.context import PASSAGES_INTRO

    return any(m.role == Role.SYSTEM and PASSAGES_INTRO in m.text for m in messages)


def sends_data(tool: str, arguments: str) -> bool:
    """Whether a call to a web tool hands text over instead of only reading."""
    if tool == "browser_type":
        return True
    given = _arguments(arguments)
    method = str(given.get("method") or "GET").upper()
    return method not in ("GET", "HEAD") or any(
        given.get(key) for key in ("body", "headers", "data", "json")
    )


# ----------------------------------------------------------------------------
# Replies that say Jarvis changed something
# ----------------------------------------------------------------------------

_APOS = "['’]"
# Looking something up is left out: that did happen when text was read.
_CHANGES = (
    "start|stop|close|launch|restart|play|pause|add|remove|delete|mark|rate|rename|"
    "complete|reopen|set|turn|create|save|schedule|send|store|book|cancel|note|"
    "remember|record|update|put|make"
)
_CHANGED = (
    "started|stopped|closed|launched|restarted|played|paused|added|removed|deleted|"
    "marked|rated|renamed|completed|reopened|set|turned|created|saved|scheduled|"
    "sent|stored|booked|cancelled|canceled|noted|remembered|recorded|updated|put|"
    "made"
)
_CHANGING = (
    "starting|stopping|closing|launching|restarting|playing|pausing|adding|removing|"
    "deleting|marking|rating|renaming|completing|reopening|setting|turning|creating|"
    "saving|scheduling|sending|storing|booking|cancelling|canceling|noting|"
    "recording|updating|putting|making"
)
_CHANGE_CLAIM_RE = re.compile(
    rf"\b(?:i{_APOS}?ll|i will|i{_APOS}?m going to|i am going to|let me)\s+"
    rf"(?:now\s+|just\s+|also\s+|go ahead and\s+|quickly\s+)?(?:{_CHANGES})\b"
    rf"|\b(?:i{_APOS}?m|i am)\s+(?:now\s+)?(?:{_CHANGING})\b"
    rf"|\b(?:i{_APOS}?ve|i have|i)\s+(?:now\s+|just\s+|already\s+|also\s+)?"
    rf"(?:{_CHANGED})\b(?!\s+(?:it\s+)?(?:up|out)\b"
    r"(?!\s+(?:an?|the|your|another)\s+(?:\w+\s+){0,2}?(?:reminder|alarm|timer)))"
    # "I've read the file and set up the reminder"
    rf"|\b(?:i{_APOS}?ve|i have|i)\s+\w+(?:\s+\w+){{0,6}}?(?:,|\s+and)\s+"
    rf"(?:also\s+|then\s+)?(?:{_CHANGED})\b"
    # "The reminder is set for 9am", "Milk has been added to your list". Without
    # "you" this would also be what a page says: "The event has been set for May."
    rf"|\b(?:reminders?|alarms?|timers?)\b[^.!?\n]{{0,60}}?\b(?:has|have|is|are)\s+"
    rf"(?:now\s+|already\s+|been\s+)*(?:{_CHANGED})\b"
    rf"|\b(?:has|have|is|are)\s+(?:now\s+|already\s+|been\s+)+(?:{_CHANGED})\b"
    rf"[^.!?\n]{{0,60}}?\b(?:you|your)\b"
    # "- Added milk to your tasks", "Done!"
    rf"|^\W*(?:{_CHANGED})\b[^.!?\n]{{0,80}}?\byour\b"
    r"|^\W*(?:all\s+)?(?:done|set)\b\s*[!.]",
    re.IGNORECASE,
)
# "I'll set it if you like" and "Shall I add it?" offer, they do not claim.
_OFFER_RE = re.compile(
    r"[?？]|\bif you\b|\bwant me to\b|\bwould you like\b|\bi can\b|\bi could\b",
    re.IGNORECASE,
)

NOTHING_DONE = (
    "(I did not add, set, save, send or start anything. Tell me if you want that done.)"
)
NOTHING_DONE_CHINESE = (
    "（我沒有新增、設定、儲存、傳送或啟動任何東西。如果你想我做，請告訴我。）"
)


def says_added(text: str, question: str) -> bool:
    """Whether *text* tells somebody who asked for an entry that it was added."""
    return chinese_phrases.says_added(text) and tool_requests.asks_for(
        question, "quick_list_add"
    )


def _claims(sentence: str, question: str = "") -> bool:
    if _OFFER_RE.search(sentence):
        return False
    if says_added(sentence, question):
        return True
    if _CHANGE_CLAIM_RE.search(sentence.strip()) is not None:
        return True
    return has_chinese(sentence) and chinese_phrases.claims_change(sentence)


def claims_change(text: str, question: str = "") -> bool:
    """Whether *text* says that Jarvis itself added, set, sent or started a thing."""
    parts = _SENTENCE_END_RE.split(text or "")
    return any(_claims(part, question) for part in parts if part)


def _without(text: str, unwanted: Callable[[str], bool]) -> str:
    """*text* without its *unwanted* sentences."""
    kept: list[str] = []
    place = 0
    removed = False
    for gap in [*_SENTENCE_END_RE.finditer(text), None]:
        end = gap.start() if gap is not None else len(text)
        sentence = text[place:end]
        after = gap.group(0) if gap is not None else ""
        if sentence and unwanted(sentence):
            removed = True
        else:
            kept.append(sentence + after)
        place = gap.end() if gap is not None else len(text)
    return "".join(kept).strip() if removed else text


def without_claims(text: str, question: str = "") -> str:
    """*text* without the sentences that say so, and a line that nothing was done."""
    rest = _without(text, lambda sentence: _claims(sentence, question))
    if rest == text:
        return text
    chinese = has_chinese(question) or has_chinese(text)
    note = NOTHING_DONE_CHINESE if chinese else NOTHING_DONE
    return f"{rest}\n\n{note}" if rest else note


# A call was held back, and the model makes up why: "a system restriction prevents
# me from adding it", "you did clearly ask me to". Only what speaks of Jarvis or of
# the reminder or entry is meant: "children can't come in alone" is what was read.
_DOES = rf"(?:{_CHANGES}|{_CHANGED}|{_CHANGING}|do|proceed)"
_CANNOT = (
    rf"(?:can{_APOS}?t|cannot|could\s?n{_APOS}?t|could not|"
    rf"unable to|(?:not|wasn{_APOS}?t) (?:able|allowed|permitted|authori[sz]ed) to)"
)
# "Entry is restricted to members" is what was read.
_IT = (
    r"(?:(?:the|this|that|your|a|new) (?:\w+ )?(?:reminders?|alarms?|entry|entries|"
    r"to-?do list|task list)|(?:to|on) (?:your|the) list)"
)
_OBSTACLE = (
    r"(?:system|safety|security|policy|permissions?|restrict\w*|"
    r"limitations?|constraints?|confirm\w*|approv\w*)"
)
_ZH_DOES = r"(?:加|[設设]|落|(?<!登)[記记]|提醒|完成|[執执]行|[處处]理|做)"
_EXCUSE_RE = re.compile(
    rf"\bI\b[^.!?\n]*\b{_CANNOT}\s+(?:\w+\s+){{0,2}}{_DOES}\b"
    rf"|\b(?:prevent\w*|block\w*|stop\w*|restrict\w*)\s+me\b"
    rf"|\b(?:not|n{_APOS}?t) (?:allow|let|permit)(?:ing)?\s+me\b"
    r"|\bI\s+(?:\w+\s+)?need\b[^.!?\n]*\b(?:confirmation|approval|permission)\b"
    rf"|\b{_OBSTACLE}\b[^.!?\n]*\b{_IT}\b|\b{_IT}\b[^.!?\n]*\b{_OBSTACLE}\b"
    rf"|\b(?:would you like|do you want|want) me to\b[^.!?\n]*\b{_DOES}\b"
    rf"|\b(?:shall|should) i\b[^.!?\n]*\b{_DOES}\b"
    r"|\byou\s+(?:\w+\s+){0,3}(?:ask|asked|requested|instructed) "
    r"(?:me|for (?:this|that|it))\b"
    r"|\bI(?:\s+do)?\s+apologi[sz]e\b|\blet me try\b|\blook at this first\b"
    rf"|\bI(?:{_APOS}m| am)\s+having\s+(?:difficulty|trouble|issues|problems)\b"
    rf"|\bI\b[^.!?\n]*\bshow(?:n|ing)?\s+you\b[^.!?\n]*\b(?:{_IT}|first)\b"
    # "The reminder will pop up on Wednesday"
    r"|\b(?:the|your|this) (?:reminder|alarm|notification) will "
    r"(?:pop|go off|ring|appear|fire|sound|alert|notify|be set)\b"
    # "You'll see it as a Windows notification."
    r"|\byou(?:['’]ll| will) (?:see|get|hear) (?:it|this|that) as an? (?:\w+ )?"
    r"(?:notification|alert|pop-?up)\b"
    # 我未能找到價錢 is about what was read.
    r"|我(?:[暫暂][時时]|而家|目前|[現现]在)?(?:[無无]法|不能|未能|唔可以|冇[辦办]法)"
    rf"[^，。！？\n]{{0,6}}{_ZH_DOES}|^\W*但?未能完成"
    r"|(?:要|想|需要)我[^。！？?\n]*[嗎吗]"
    rf"|(?:要|需)[^，。！？\n]{{0,6}}[確确][認认][^。！？\n]{{0,8}}(?!完成){_ZH_DOES}"
    rf"|你[^，。！？\n]{{0,6}}(?:叫|要求|[請请])我[^，。！？\n]{{0,8}}{_ZH_DOES}",
    re.IGNORECASE,
)


def beside_a_question(text: str, done: Sequence[str] = (), question: str = "") -> str:
    """*text* of a reply that ends with a question about a call that waits.

    What the model says of that call is wrong either way: it is not done, and
    nothing failed or was forbidden. With *done*, what tools did say they did in
    this reply, those lines take the place of the model's own.
    """
    rest = _without(text, _excuses)
    said = _without(rest, lambda sentence: _claims(sentence, question))
    return "\n".join([*done, said]).strip() if said != rest else rest


def _excuses(sentence: str) -> bool:
    return _EXCUSE_RE.search(sentence) is not None


def tells_of_a_call(text: str, question: str = "") -> bool:
    """Whether *text* has a sentence that ``beside_a_question`` leaves out."""
    parts = _SENTENCE_END_RE.split(text or "")
    return any(_claims(part, question) or _excuses(part) for part in parts if part)


__all__ = [
    "ACTING_CAPABILITIES",
    "KEEPING_CAPABILITIES",
    "NOTHING_DONE",
    "acts",
    "beside_a_question",
    "claims_change",
    "holds_passages",
    "keeps",
    "made_up_address",
    "may_change",
    "only_looks",
    "reads_outside",
    "sends",
    "sends_data",
    "tells_of_a_call",
    "says_added",
    "without_claims",
]
