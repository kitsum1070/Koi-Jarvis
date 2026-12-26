"""Which language lyrics are in, and whether they are only a romanisation of it.

Lyrics sites file several texts under one title: the words as sung, the same
words spelt in Latin letters (romaji, pinyin...) and translations. Telling
them apart needs no model: the writing system settles most languages, and
small lists of very common words settle the rest.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

#: Letters read at most; a chorus further on changes nothing.
_MAX_CHARS = 6000
#: This share of letters in a writing system makes it the language of the text:
#: Korean and Japanese pop mixes in a lot of English.
_MIN_SHARE = 0.2
#: Below this many letters nothing is said about a text.
_MIN_LETTERS = 20

_SCRIPT_LANG = {
    "HIRAGANA": "ja",
    "KATAKANA": "ja",
    "HANGUL": "ko",
    "CJK": "zh",
    "CYRILLIC": "ru",
    "ARABIC": "ar",
    "HEBREW": "he",
    "THAI": "th",
    "DEVANAGARI": "hi",
    "GREEK": "el",
    "BENGALI": "bn",
    "TAMIL": "ta",
    "TELUGU": "te",
    "GURMUKHI": "pa",
    "GUJARATI": "gu",
    "MALAYALAM": "ml",
    "KANNADA": "kn",
    "GEORGIAN": "ka",
    "ARMENIAN": "hy",
    "KHMER": "km",
    "LAO": "lo",
    "MYANMAR": "my",
}

#: Very common words, for languages written in Latin letters.
_WORDS = {
    "en": "the you and i to me it my in is that of on your we be all for with don't"
    " i'm it's what this so but just know can like when no not are was she he",
    "es": "que de no la el y en un una mi me tu te es lo por con se yo si para como"
    " pero más quiero está los las del al ya amor",
    "fr": "je de la et le que tu pas les à un en est mon moi dans ne une pour on des"
    " toi qui me c'est j'ai il elle mais sur ton du nous",
    "de": "ich du und die der das nicht ist es wir ein mich in mir zu dich den mit so"
    " auf was wie dir bin hast sie eine für noch wenn",
    "it": "che di e non la il un mi per sei è io ti a con ma tu una come del più sono"
    " se lo le amore nel mio",
    "pt": "que não de eu e você o a me um se é meu pra do uma mais no na com por te"
    " minha em mas amor vai seu",
    "nl": "ik je de en het een niet van is dat in met voor me mijn wat op zijn maar"
    " naar jij",
    "sv": "jag och du det att är en som inte på i mig för med den om av vi har dig",
    "is": "og í að á ég þú er það sem ekki með við um en mér þig hér minn",
    "id": "yang aku kau dan di tak ku ini itu dengan cinta kamu untuk hati tidak ada"
    " akan kita saat bila",
    "tr": "bir ve bu ben sen ne beni seni gibi için var yok da de mi benim çok her"
    " aşk değil",
    "pl": "nie się i w na to że jest mnie ja ty mi co jak z do tak już ale moje",
    "tl": "ang ng sa ako ikaw na mo ko ay hindi lang kung mga aking pag puso kita",
    "vi": "anh em không là và có một người cho những đã yêu ta mình trong nơi",
}
#: The same for romanised text. One of these alone proves nothing ("no", "to").
_ROMAN_WORDS = {
    "ja": "wa no ni wo ga de te to mo kara desu boku kimi nai kono sono ano dake made"
    " o wo watashi anata ima koe yume sekai kokoro mata zutto suki shite iru sora yo"
    " ne na da ka demo",
    "ko": "neoui neo na nae nan neon geu i eopseo eomneun neun eun reul eul hae"
    " eseo ireoke saranghae"
    " geudae nareul neoreul uri modu deo jom hago jigeum maeumi gateun nega naega"
    " niga",
    "zh": "de wo ni shi bu le zai you yi ge ta men hen dou ren mei hai xiang ai"
    " zhe na xin yao dao hui lai wei zhi jiu guo neng ngo nei hai m4 dik",
    "hi": "hai mein tum ki ka ke ho se tera meri tere mere na hi toh main hoon ko"
    " teri mera pyar dil jo yeh ye kya bhi tu mujhe ab kar jaana hain aur ne",
    "ru": "ya ne ty na i chto eto kak menya tebya my vse no net moy ja nye ty mne"
    " tolko byl gde",
    "ar": "ya el ana enta wala fi habibi alby w ma lik omri albi eih leih enti da"
    " leil min 3al wel kol inta",
    "el": "kai na to den mou sou tha me se ti oti pou ki mas gia mia s'agapo ston"
    " ena ta sto",
}
_WORD_SETS = {k: frozenset(v.split()) for k, v in _WORDS.items()}
_ROMAN_SETS = {k: frozenset(v.split()) for k, v in _ROMAN_WORDS.items()}

_TOKEN = re.compile(r"[^\W\d_]+(?:['\N{RIGHT SINGLE QUOTATION MARK}][^\W\d_]+)*")
_ROMAJI = re.compile(
    r"^(?:(?:[kstpgzdbcjfhmnrwyv]|[kgnhbpmr]y|ch|sh|ts|dz|tch|kk|ss|tt|pp|ssh|kky|ppy)?"
    r"[aeiou]|n)+$"
)
_KOREAN_SPELLING = re.compile(r"eo|eu|ae[^aeiou]?|yeo|kk|jj")
_PINYIN = re.compile(
    r"^(?:zh|ch|sh|[bpmfdtnlgkhjqxrzcsyw])?"
    r"(?:iang|iong|uang|ang|eng|ing|ong|iao|ian|uai|uan|ai|ei|ao|ou|an|en|in|un"
    r"|ia|ie|iu|ua|uo|ui|ue|er|a|e|i|o|u|v)$"
)
#: Vowels with the marks pinyin uses for the first and third tone.
_TONES = set("āēīōūǖǎěǐǒǔǚ")
_VIETNAMESE = set("ơưđạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ")


@dataclass(frozen=True)
class Language:
    """``code`` is "" when the text is too short or too odd to say."""

    code: str = ""
    #: Words of ``code`` spelt in Latin letters.
    romanised: bool = False
    #: The writing system most letters are in ("LATIN", "CJK", "HANGUL"...).
    script: str = ""
    #: Share of letters in the language's own writing system.
    share: float = 0.0

    @property
    def latin(self) -> bool:
        return self.script == "LATIN"


def script_of(ch: str) -> str:
    """The writing system of one letter, as Unicode names it."""
    if ch < "\u0250":
        return "LATIN"
    name = unicodedata.name(ch, "")
    first = name.split(" ", 1)[0]
    if first in ("HALFWIDTH", "FULLWIDTH"):
        return "KATAKANA" if "KATAKANA" in name else "LATIN"
    if first == "KATAKANA-HIRAGANA":
        return "KATAKANA"
    return first


def scripts(text: str) -> Counter[str]:
    return Counter(script_of(ch) for ch in text if ch.isalpha())


def _roman_language(words: list[str]) -> str:
    n = len(words)
    if n < 8:
        return ""
    plain = ["".join(_strip_marks(ch) for ch in w) for w in words]
    toned = sum(1 for w in words if set(w) & _TONES)

    def common(code: str) -> float:
        return sum(1 for w in plain if w in _ROMAN_SETS[code]) / n

    romaji = sum(1 for w in plain if _ROMAJI.match(w)) / n
    pinyin = sum(1 for w in plain if _PINYIN.match(w)) / n
    korean = sum(1 for w in plain if _KOREAN_SPELLING.search(w)) / n
    if pinyin >= 0.8 and (toned / n >= 0.2 or common("zh") >= 0.25):
        return "zh"
    if romaji >= 0.75 and common("ja") >= 0.15:
        return "ja"
    if korean >= 0.25 and common("ko") >= 0.04:
        return "ko"
    best = max(("hi", "ru", "ar", "el"), key=common)
    return best if common(best) >= 0.18 else ""


def _strip_marks(ch: str) -> str:
    return unicodedata.normalize("NFD", ch)[0] if ch >= "\u00c0" else ch


def _latin_language(words: list[str]) -> tuple[str, bool]:
    n = len(words) or 1
    if sum(1 for w in words if set(w) & _VIETNAMESE) / n >= 0.2:
        return "vi", False
    score = {c: sum(1 for w in words if w in s) / n for c, s in _WORD_SETS.items()}
    best = max(score, key=lambda c: score[c])
    roman = _roman_language(words)
    if roman:
        shared = sum(1 for w in words if w in _ROMAN_SETS[roman]) / n
        # "no", "to", "de" and "na" are common everywhere: romanised text
        # must look more like that than like any European language.
        if shared > score[best] or score[best] < 0.12:
            return roman, True
    return (best, False) if score[best] >= 0.08 else ("", False)


@lru_cache(maxsize=512)
def language_of(text: str) -> Language:
    """The language of lyrics given as plain text (no time stamps)."""
    text = unicodedata.normalize("NFC", (text or "")[:_MAX_CHARS])
    count = scripts(text)
    total = sum(count.values())
    if total < _MIN_LETTERS:
        # Too little to judge the words; the writing system still tells.
        other = [s for s in count if s in _SCRIPT_LANG and count[s] >= 2]
        if not other:
            return Language(script="LATIN" if count.get("LATIN") else "")
    kana = count.get("HIRAGANA", 0) + count.get("KATAKANA", 0)
    han = count.get("CJK", 0)
    top = count.most_common(1)[0][0] if count else ""
    own = {
        "ja": kana + han if kana >= max(3, 0.08 * (kana + han)) else 0,
        "zh": han,
    }
    for script, n in count.items():
        code = _SCRIPT_LANG.get(script)
        if code and code not in ("ja", "zh"):
            own[code] = n
    if own["ja"]:
        own["zh"] = 0
    code, letters = max(own.items(), key=lambda kv: kv[1])
    if letters >= _MIN_SHARE * total:
        if code == "ru" and set(text) & set("іїєґІЇЄҐ"):
            code = "uk"
        return Language(code, False, top, letters / total)
    words = [w.casefold().replace("\u2019", "'") for w in _TOKEN.findall(text)]
    latin, romanised = _latin_language(words)
    share = count.get("LATIN", 0) / total if total else 0.0
    return Language(latin, romanised, "LATIN", 0.0 if romanised else share)


__all__ = ["Language", "language_of", "script_of", "scripts"]
