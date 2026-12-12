"""Keeps Chinese translations in the script and wording the reader asked for.

Google has no Hong Kong model ("zh-HK" returns Taiwan wording) and now and
then answers one sentence of a Traditional translation in Simplified
characters. Sentences in the wrong script are converted with OpenCC when it
is installed (it comes with the ``voiceclip`` extra), and for Hong Kong the
common Taiwan words are swapped for the ones used in Hong Kong.
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: Taiwan wording to Hong Kong wording. Longer matches win, so the first two
#: entries keep "mollusc" from turning into "software animal".
HK_WORDS = {
    "軟體動物": "軟體動物",
    "硬體動物": "硬體動物",
    "計程車": "的士",
    "軟體": "軟件",
    "硬體": "硬件",
    "網際網路": "互聯網",
    "網路": "網絡",
    "線上": "網上",
    "資料庫": "數據庫",
    "印表機": "打印機",
    "螢幕": "屏幕",
    "簡訊": "短訊",
    "行動電話": "流動電話",
    "部落格": "網誌",
    "數位": "數碼",
    "視訊": "視像",
    "解析度": "解像度",
    "人工智慧": "人工智能",
    "智慧型手機": "智能手機",
    "智慧型": "智能",
    "雷射": "激光",
    "品質": "質素",
    "專案": "項目",
    "身分證": "身份證",
    "身分": "身份",
    "捷運": "地鐵",
    "公車": "巴士",
    "腳踏車": "單車",
    "自行車": "單車",
    "摩托車": "電單車",
    "機車": "電單車",
    "冰淇淋": "雪糕",
    "優格": "乳酪",
    "鳳梨": "菠蘿",
    "便利商店": "便利店",
    "洗髮精": "洗頭水",
    "紐西蘭": "新西蘭",
    "義大利": "意大利",
    "雪梨": "悉尼",
    "寮國": "老撾",
    "沙烏地阿拉伯": "沙地阿拉伯",
    "肯亞": "肯尼亞",
    "奈及利亞": "尼日利亞",
    "歐巴馬": "奧巴馬",
    "川普": "特朗普",
    "賓士": "平治",
    "裡": "裏",
}
_HK_RE = re.compile("|".join(sorted(map(re.escape, HK_WORDS), key=len, reverse=True)))

#: Sentence ends, so one stray sentence is converted without touching the rest.
_SENTENCES = re.compile(r"[^。！？；\n]*[。！？；\n]?")


def is_chinese(lang: str) -> bool:
    return (lang or "").split("-")[0].lower() in {"zh", "yue"}


def google_target(target: str) -> str:
    """The language code to ask Google for."""
    return "zh-TW" if target == "zh-HK" else target


@lru_cache(maxsize=8)
def _converter(config: str) -> Optional[Any]:
    try:
        from opencc import OpenCC  # noqa: PLC0415

        return OpenCC(config)
    except Exception:  # not installed, or a config missing
        logger.debug("OpenCC %s not available", config, exc_info=True)
        return None


def _convert(text: str, config: str) -> str:
    conv = _converter(config)
    return conv.convert(text) if conv else text


def _script(sentence: str) -> str:
    """ "simplified", "traditional" or "" when the characters fit both."""
    to_trad = _convert(sentence, "s2t")
    to_simp = _convert(sentence, "t2s")
    if to_trad != sentence and to_simp == sentence:
        return "simplified"
    if to_simp != sentence and to_trad == sentence:
        return "traditional"
    return ""


def hong_kong_words(text: str) -> str:
    return _HK_RE.sub(lambda m: HK_WORDS[m.group(0)], text)


def finish(text: str, target: str) -> str:
    """Puts a Chinese translation into ``target``'s script and wording."""
    if not text or target not in {"zh-HK", "zh-TW", "zh-CN"}:
        return text
    want = "simplified" if target == "zh-CN" else "traditional"
    config = {"zh-HK": "s2hk", "zh-TW": "s2tw", "zh-CN": "t2s"}[target]
    parts = []
    for sentence in _SENTENCES.findall(text):
        script = _script(sentence) if sentence.strip() else ""
        parts.append(
            _convert(sentence, config) if script and script != want else sentence
        )
    out = "".join(parts)
    return hong_kong_words(out) if target == "zh-HK" else out
