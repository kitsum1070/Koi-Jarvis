"""Which of the things in Jarvis's question an answer agrees to.

A question can show several reminders and list entries ("Shall I add these to
your list: ..."). "Yes" and "both" are about all of them
(``tool_requests.says_again_of_all``). "Yes, the first one", "only the eggs" and
第一個 name some, and those run as they were shown. An answer that is about the
question and does not say clearly which ones is asked back, by the code: the
model would make new calls, or make up a reason for having done nothing.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Optional

from openjarvis.agents.chinese_phrases import fold
from openjarvis.agents.tool_requests import Waiting, _tokens, says_again_of_all
from openjarvis.core.chinese import has_chinese

_ORDER = "first second third fourth fifth sixth seventh eighth ninth tenth".split()
_ZH_ORDER = "一二三四五六七八九十"
_PLACE_RE = re.compile(
    r"\b(?P<word>{})\b|\b(?P<nth>\d{{1,2}})(?:st|nd|rd|th)\b|"
    r"(?:\b(?:number|no|nr)\b\.?\s*|#\s*)(?P<number>\d{{1,2}})\b|\b(?P<last>last)\b".format(
        "|".join(_ORDER)
    )
)
_ZH_PLACE_RE = re.compile(
    r"第(?P<word>[一二三四五六七八九十]|\d{1,2})(?![一二三四五六七八九十百\d])[个项樣样條条]?|"
    r"(?P<first>[头頭]一?[个项樣样條条])|(?P<last>(?:最[后後尾]|尾)[一嗰]?[个项樣样條条])"
)
_ONLY_NUMBERS_RE = re.compile(r"\d{1,2}(?:(?: and |[\s,&+]+)\d{1,2})*")
# "Wait, one second" names no place, and "the first two" names no single one.
_WAIT_RE = re.compile(r"\b(?:one|a|just|half a) (?:second|sec|moment)\b")
_SOME_RE = re.compile(
    r"\b(?:first|last|next) (?:\d|two|three|four|five|few|half)\b|"
    r"(?:[头頭]|最[后後尾])[两兩二三四五][个项樣样條条]"
)
# Words that name nothing, and those that speak of how many.
_COUNT = frozenset(
    "one ones both all everything each this that two three four five six seven "
    "eight nine ten".split()
)
_SMALL = _COUNT | frozenset(
    "it them these those the a an to my on of and me please now then just only thank "
    "you i want would like off yes yeah ok okay".split()
)
# In a question about a reminder and an entry, "add it" is about the entry.
_KINDS = {
    "reminder_set": re.compile(r"\b(?:remind(?:er)?s?|set)\b|提醒|提我|[設设]定?"),
    "quick_list_add": re.compile(r"\b(?:add|put|lists?|tasks?)\b|清[单單]|加入?"),
}
_LIMITS = frozenset("just only the".split())
_ZH_SMALL_RE = re.compile(
    r"净系|淨系|只系|就得|就好|就可以|就够|就夠|嗰|清单|唔该|谢谢|多谢|"
    r"[我要加入落到把将设定完成只就啦呀啊喇吖吧嘅的咯先同和与跟、那这呢都]|"
    r"[两兩二三四五六七八九十]?[个项樣样條条]"
)
_ZH_COUNT_RE = re.compile(r"[两兩二三四五六七八九十][个项樣样條条]|[嗰那这呢]|都|全|晒")
_ZH_LIMIT_RE = re.compile(r"只|净系|淨系|就")
_NOT_RE = re.compile(
    r"\b(?:no|not|but|except|without|don'?t|skip|leave|minus|apart from|other than|"
    r"cancel|forget|delete|remove|drop|ignore|instead)\b"
)
_ZH_NOT_RE = re.compile(r"唔(?!该)|不|除|冇|没|别|但|取消|[删刪]|咪|免|无需|算")


def which_ones(
    text: str, calls: Sequence[Waiting], *, yes: bool = False
) -> Optional[list[int]]:
    """The places in *calls* of those that the answer *text* agrees to.

    *text* is what the answer says after its yes, if *yes*. No places are for an
    answer about the question that does not say clearly which ones. None is for a
    message about something else, or one that changes what was shown.
    """
    if re.search("[?？]", text):
        return None
    several = len(calls) > 1
    joins = all(call.can_join() for call in calls)
    # "Add them all" is a yes to a question about one entry as well.
    asked = [(call.tool, call.arguments) for call in calls]
    if says_again_of_all(text, asked if several or not joins else asked * 2, yes=yes):
        return list(range(len(calls)))
    said = " ".join(fold(text).lower().replace("’", "'").split())
    chinese = has_chinese(said)
    if not said or not joins:
        return None
    place_re = _ZH_PLACE_RE if chinese else _PLACE_RE
    if several and _SOME_RE.search(said):
        return []
    if _WAIT_RE.search(said):
        return None
    if _ONLY_NUMBERS_RE.fullmatch(said):
        places, rest = [int(n) - 1 for n in re.findall(r"\d+", said)], ""
    else:
        places = [_place(m, len(calls)) for m in place_re.finditer(said)]
        rest = place_re.sub(" ", said)
    kinds = [tool for tool, words in _KINDS.items() if words.search(rest)]
    if kinds and not any(call.tool in kinds for call in calls):
        return None
    for words in _KINDS.values():
        rest = words.sub(" ", rest)
    not_re = _ZH_NOT_RE if chinese else _NOT_RE
    refuses = not_re.search(rest) is not None
    find = _named_in_chinese if chinese else _named
    named = find(not_re.sub(" ", rest), calls, yes)
    if named is None:
        # It has a word that is in none of them: "yes, but at 10".
        return None
    if refuses:
        # "Yes, but not the eggs". A plain no is for the model to answer.
        return [] if places or named or _speaks_of_some(rest, chinese) else None
    if any(not 0 <= place < len(calls) for place in places):
        return []
    if places:
        # "The first one, the milk" says one thing twice, or two things.
        chosen = sorted(set(places))
        return chosen if not named or named == chosen else []
    if named:
        return named if named != _UNCLEAR else []
    if several and len({call.tool for call in calls}) > 1 and kinds:
        of_kind = [n for n, call in enumerate(calls) if call.tool in kinds]
        return of_kind if yes and len(of_kind) == 1 else []
    if _speaks_of_some(rest, chinese):
        # "Yes, both" to a question about one thing is a yes to it.
        return [0] if yes and not several else []
    return list(range(len(calls))) if yes else None


def _place(match: re.Match[str], count: int) -> int:
    parts = match.groupdict()
    if parts["last"]:
        return count - 1
    if parts.get("first"):
        return 0
    word = parts["word"] or parts.get("nth") or parts.get("number") or ""
    if word.isdigit():
        return int(word) - 1
    return _ZH_ORDER.index(word) if word in _ZH_ORDER else _ORDER.index(word)


def _speaks_of_some(said: str, chinese: bool) -> bool:
    if chinese:
        return _ZH_COUNT_RE.search(said) is not None
    return bool(_COUNT & set(_tokens(said)))


# The answer names something that the question has more than one of.
_UNCLEAR = [-1]


def _named(said: str, calls: Sequence[Waiting], yes: bool) -> Optional[list[int]]:
    """The places of the calls that *said* names, or None when it has other words."""
    words = _tokens(said)
    wanted = {word for word in words if word not in _SMALL}
    if not wanted:
        return []
    names = [{w for w in _tokens(call.words()) if w not in _SMALL} for call in calls]
    exact = [place for place, name in enumerate(names) if name == wanted]
    if exact:
        return _only(exact)
    whole = [place for place, name in enumerate(names) if name and name <= wanted]
    if whole and set().union(*(names[place] for place in whole)) == wanted:
        # "Pancetta and eggs", when there are not two kinds of eggs.
        same = {frozenset(names[place]) for place in whole}
        return whole if len(same) == len(whole) else _UNCLEAR
    # "Milk" alone may be a new wish, where the question shows "milk powder".
    if not yes and not _LIMITS & set(words):
        return None
    return _only([place for place, name in enumerate(names) if wanted <= name])


def _named_in_chinese(
    said: str, calls: Sequence[Waiting], yes: bool
) -> Optional[list[int]]:
    """``_named`` for an answer in Chinese, whose words have no gaps."""

    def bare(text: str) -> str:
        return re.sub(r"[\W_]", "", _ZH_SMALL_RE.sub("", text))

    wanted = bare(said)
    if not wanted:
        return []
    names = [bare(fold(call.words()).lower()) for call in calls]
    exact = [place for place, name in enumerate(names) if name == wanted]
    if exact:
        return _only(exact)
    if not yes and not _ZH_LIMIT_RE.search(said):
        return None
    return _only([place for place, name in enumerate(names) if wanted in name])


def _only(found: list[int]) -> Optional[list[int]]:
    return (found if len(found) == 1 else _UNCLEAR) if found else None


def ask_back(count: int, *, chinese: bool = False) -> str:
    """What to say above the question when the answer to it was not clear."""
    if count == 1:
        return "我只問了一項：" if chinese else "There is only this one in my question:"
    if chinese:
        return "你想要哪一項？全部都要就說「好」，或者說「第一個」、「第二個」。"
    return 'Which ones? Say "yes" for all of them, or for example "the first one".'


def not_the_rest(count: int, *, chinese: bool = False) -> str:
    """What to say when *count* things of the question were not carried out."""
    if chinese:
        return "（問題裡的另外一項沒有做。）" if count == 1 else "（其他項目沒有做。）"
    return f"({'The other one was' if count == 1 else 'The others were'} not done.)"


__all__ = ["ask_back", "not_the_rest", "which_ones"]
