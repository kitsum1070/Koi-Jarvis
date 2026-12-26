"""Short messages and replies in Chinese, Cantonese and Mandarin.

The Chinese half of ``quick_commands`` and of the orchestrator's checks: what
"暫停" or "下一首" asks for, whether a message only says thanks, and whether a
reply claims that something was done. As in English, a command has to be the
whole message, and anything longer or less clear goes to the model.
"""

from __future__ import annotations

import re
from typing import Any, Optional

# The patterns below are in Simplified characters. This turns the Traditional
# ones that matter to them into the same, so they work without OpenCC.
_TRADITIONAL = (
    "暫樂聲靜調減較細開啟動關繼續復換轉聽現這麼誰邊緊詞顯隱幫煩請該謝過個經為會將馬剛設標創"
    "尋儲記錄發刪嗎時點還沒問題讓幾號處係話氣視頻從給買寫預約訂閉網鐘禮週灣東倫敦紐韓國澳門"
    "廣陸內沖繩岡爾來亞羅蘭馬溫華頓溝舊杉磯圖倫徹內長兩裡歡無啱曬"
)
_SIMPLIFIED = (
    "暂乐声静调减较细开启动关继续复换转听现这么谁边紧词显隐帮烦请该谢过个经为会将马刚设标创"
    "寻储记录发删吗时点还没问题让几号处系话气视频从给买写预约订闭网钟礼周湾东伦敦纽韩国澳门"
    "广陆内冲绳冈尔来亚罗兰马温华顿沟旧杉矶图伦彻内长两里欢无啱晒"
)
_FOLD = str.maketrans(_TRADITIONAL, _SIMPLIFIED)

_LEAD = re.compile(
    r"^(?:(?:hey|hi|ok|嗨|喂)?\s*(?:jarvis|koi)\s*"
    r"|唔该晒?|麻烦晒?你?|请你?|可唔可以|可不可以|可以|你?(?:帮我|同我))+\s*",
    re.IGNORECASE,
)
_END = re.compile(
    r"(?:\s*(?:jarvis|koi)|唔该晒?|谢谢|多谢|[呀啊啦喇吖㗎呢嘛吧哦喎])+$", re.IGNORECASE
)
_PUNCTUATION = re.compile(r"[\s。！？!?，,、.~～]+")


def fold(text: str) -> str:
    """*text* with the characters used here in Simplified."""
    return (text or "").replace("’", "'").translate(_FOLD)


def _plain(text: str) -> str:
    """No wake word, politeness, particles or punctuation."""
    text = _PUNCTUATION.sub(" ", fold(text).lower()).strip()
    return _END.sub("", _LEAD.sub("", text)).strip()


# ----------------------------------------------------------------------------
# Commands
# ----------------------------------------------------------------------------

_SONG = r"(?:(?:呢|这|依|嗰|那)?(?:一)?首(?:歌|音乐)?|歌曲?|音乐|影片|视频|段?片|佢|它)"
_BIT = r"(?:啲|点|一点|一啲|少少|一些|些)"

_MEDIA = [
    # A lone 停 or 繼續 is left to the model, like "stop" and "continue".
    (
        "pause",
        rf"暂停(?:一下|咗|了)?(?:播放)?{_SONG}?|(?:将|把)?{_SONG}暂停(?:一下)?"
        rf"|停(?:止|咗|了|下|低)?(?:播放?)?{_SONG}|停止?播放?",
    ),
    ("play", rf"播放|(?:继续|恢复)(?:播放?|听){_SONG}?|继续{_SONG}|播返{_SONG}?"),
    (
        "next",
        r"(?:播放?|跳(?:去|到)|去|听|转)?下一?(?:首|曲)歌?"
        r"|(?:换|跳过?|转|cut)(?:一|咗)?(?:(?:呢|这)?首歌?|歌)|切歌",
    ),
    ("previous", r"(?:播放?|返去?|回到|听)?上一?(?:首|曲)歌?"),
    (
        "status",
        r"(?:呢|这|依)首歌?(?:系|是|叫)?(?:乜|咩|乜嘢|什么)(?:歌名?|名)?"
        r"|(?:而家|依家|现在)?(?:播紧|正在播放?|在播放?)(?:的|嘅)?(?:系|是)?"
        r"(?:边首|乜|咩|乜嘢|什么)(?:歌|音乐)?"
        r"|(?:呢|这|依)首歌?(?:系|是)?(?:边个|谁)唱(?:的|嘅)?",
    ),
    ("mute", r"静音|关(?:掉|咗|了)?声音?|熄声"),
    ("unmute", r"(?:取消|解除)静音|开返?声音?"),
    (
        "volume_up",
        rf"大声{_BIT}|(?:较|开|调|校)大声?{_BIT}?"
        rf"|(?:调高|调大|较大|加大|提高)音量|音量(?:调高|调大|加大|大){_BIT}?",
    ),
    (
        "volume_down",
        rf"[细小]声{_BIT}|(?:较|开|调|校)[细小]声?{_BIT}?"
        rf"|(?:调低|调小|较细|减低|降低|减少)音量|音量(?:调低|调小|降低|细|小){_BIT}?",
    ),
]
_COMMANDS: list[tuple[re.Pattern[str], str, dict[str, Any]]] = [
    (re.compile(rf"(?:{words})"), "media_control", {"action": action})
    for action, words in _MEDIA
]
_COMMANDS += [
    (
        re.compile(r"(?:显示|开启?|打开|show)(?:返)?歌词"),
        "lyrics",
        {"action": "show"},
    ),
    (
        re.compile(r"(?:隐藏|关闭?|关掉|关咗|熄咗?|收埋|唔要|不要)歌词"),
        "lyrics",
        {"action": "hide"},
    ),
    (
        re.compile(
            r"(?:睇下?|看看?|查看|列出)(?:我(?:的|嘅))?(?:所有)?提醒(?:事项)?"
            r"|(?:我(?:的|嘅)|所有)提醒(?:事项)?|我?有(?:咩|乜嘢?|什么|边啲|哪些)提醒"
        ),
        "reminder_list",
        {},
    ),
]
_VOLUME = re.compile(
    r"(?:将|把)?音量(?:调|较|校|改|设定?|set)?(?:到|至|为|做|成|去)?\s*"
    r"(?P<level>\d{1,3})\s*(?:%|％|巴仙)?"
)
_OPEN = re.compile(r"(?:打开|开启|启动|开)\s*(?P<target>.{2,60})")


def match_command(text: str) -> Optional[tuple[str, dict[str, Any]]]:
    """The tool and arguments that a short Chinese message stands for, or None."""
    phrase = _plain(text)
    for pattern, tool, arguments in _COMMANDS:
        if pattern.fullmatch(phrase):
            return tool, dict(arguments)
    volume = _VOLUME.fullmatch(phrase)
    if volume and int(volume["level"]) <= 100:
        return "media_control", {
            "action": "set_volume",
            "level": int(volume["level"]),
        }
    return None


def match_open(text: str) -> str:
    """What a message such as "打開Spotify" wants opened, or ""."""
    opened = _OPEN.fullmatch(_plain(text))
    return opened["target"] if opened else ""


_FILE = re.compile(
    "資料夾|资料夹|文件夾|文件夹|目錄|目录|檔案|档案|文件|文檔|文档|簡報|简报"
)


def names_a_file(target: str) -> bool:
    """Whether *target* says that it is a file or a folder."""
    return _FILE.search(target) is not None


_NOW = r"(?:而家|依家|宜家|现在|当地)?"
_CLOCK = re.compile(
    rf"{_NOW}(?P<place>[^\s\d而依宜现当]{{2,4}}?)?(?:的|嘅)?{_NOW}(?:时间)?(?:系|是)?"
    r"(?:几(?:多)?点钟?|几时几分)(?:了)?"
    rf"|{_NOW}(?P<place2>[^\s\d而依宜现当]{{2,4}}?)?(?:的|嘅)?{_NOW}时间"
)
_TODAY = re.compile(
    r"(?:今日|今天)(?:的|嘅)?(?:日期)?(?:系|是)?"
    r"(?:(?:几(?:多)?月)?几(?:多)?号(?:(?:星期|礼拜|周)几)?|(?:星期|礼拜|周)几|日期)"
    r"|(?:今日|今天)(?:的|嘅)?日期"
)


def match_time_question(text: str) -> Optional[tuple[str, str]]:
    """("time" or "date", place or "") for a message that only asks that."""
    phrase = _plain(text)
    if _TODAY.fullmatch(phrase):
        return "date", ""
    clock = _CLOCK.fullmatch(phrase)
    if clock:
        return "time", clock["place"] or clock["place2"] or ""
    return None


# ----------------------------------------------------------------------------
# Thanks and claims
# ----------------------------------------------------------------------------

_THANKS = re.compile(r"(?:好|得|ok)?\s*(?:多谢|谢谢|唔该|感谢)(?:你|晒|晒你|您)?")
_OK = re.compile(r"(?:好的?|得|收到|明白了?|知道了?|ok)")
# Jarvis's last message asked or offered something.
_ASKED = re.compile(
    r"[?？\ufe56]|要唔要|要不要|使唔使|需唔需要|需不需要|想唔想|想不想|系咪|是否|好唔好|好不好"
    r"|如果(?:你|您)?(?:想|需要|要)|话我知|告诉我|話我知|告訴我"
)


def asks(reply: str) -> bool:
    """Whether *reply* asks or offers something, going by its Chinese.

    The question mark counts in any width: "要我幫你開啟嗎？" ends in a full-width one.
    """
    return _ASKED.search(fold(reply)) is not None


def acknowledgement(text: str, last_reply: str = "") -> Optional[str]:
    """The reply to a message that only says "好" or "多謝", or None."""
    if asks(last_reply):
        return None
    phrase = _PUNCTUATION.sub(" ", fold(text).lower()).strip()
    phrase = re.sub(r"[呀啊啦喇吖]+$", "", phrase)
    if _THANKS.fullmatch(phrase):
        if "谢谢" not in phrase:
            return "唔使客氣。"
        return "不客氣。" if "謝" in text else "不客气。"
    return "OK。" if _OK.fullmatch(phrase) else None


# Opening and looking up also happen when something is only read.
_LOOKING = r"打开|开启|开咗|开了|搜寻|搜索|搜查|查咗|查了|查过"
_CHANGING = (
    r"开始|停止|启动|关闭|关掉|关咗|播放|播紧|播咗|暂停|添加|加入|加到"
    r"|新增|加落|加咗|加了|放入|删除|删咗|移除|标记|设定|设置|设好|设咗|设了|改名|建立|创建"
    r"|保存|储存|记低|记住|记录|记下|安排|发送|调高|调低|调大|调小|静音"
)
_FOR_YOU = r"(?:帮你|为你|同你|替你|帮您|为您)"
_ALREADY = r"(?:已经|已|正在|而家|依家|现在|即刻|马上|立即|刚刚|啱啱|会|就)"


def _claim(action: str) -> re.Pattern[str]:
    # What 將 or 把 stands before may be long: a title with its chapter.
    # After a comma or a colon comes what was read, or a translation.
    action = (
        rf"(?:(?:将|把)(?:[^。！？!?\n]{{0,12}}?|[^。！？!?\n，：:；;]{{0,60}}?)"
        rf"|[^。！？!?\n]{{0,12}}?)(?:{action})"
    )
    return re.compile(
        # "我已經幫你設定提醒", but not "要我幫你設定嗎" or "我可以幫你設定".
        rf"(?<![要想等])我{_ALREADY}+{_FOR_YOU}?{action}"
        rf"|(?<![要想等])我{_FOR_YOU}{action}"
        rf"|{_ALREADY}{_FOR_YOU}{action}"
        # A reply that starts with it: "好的，已加入清單", "正在播放音樂".
        rf"|^(?:(?:好的?|好呀|ok|收到|明白|没问题|冇问题|搞掂)[，,。！!\s]*)?"
        rf"(?:已经|已|正在){action}",
        re.IGNORECASE,
    )


_CLAIM = _claim(f"{_CHANGING}|{_LOOKING}")
_CHANGE_CLAIM = _claim(_CHANGING)


def claims_action(reply: str) -> bool:
    """Whether a Chinese *reply* says that something was done or is being done."""
    return _CLAIM.search(fold(reply).strip()) is not None


_ADDED = re.compile(r"已经?(?:加入|加到|加落|新增|添加)[咗到]?(?:你|您)")


def says_added(sentence: str) -> bool:
    """第三週嘅閱讀已經加入咗你嘅任務, which after a look at the list may be true.

    So it is only a claim to somebody who has just asked for an entry.
    """
    return _ADDED.search(fold(sentence)) is not None


def claims_change(reply: str) -> bool:
    """The same, for adding, setting, sending and starting, but not looking up."""
    return _CHANGE_CLAIM.search(fold(reply).strip()) is not None


_QUESTION = re.compile(
    r"[?？]|几时|什么|乜|咩|啥|边|点解|点样|为何|如何|怎|多少|几多|吗|是不是|系咪|谁|哪"
)
# A verb with its object or a second character, because one character is in too
# many other words: 寫了什麼 asks what was written, 幾時放假 when the holiday is.
_WANTS = {
    "keep": re.compile(
        r"提醒|提我|加入|加到|加落|加去|加埋|加[咗了个個一]|记低|记住|记下|记落|记到"
        r"|写低|写落|写入|写到|写[个個一封]|存起|存低|存入|储存|保存|建立|新增|设定|设置"
        r"|设[个個一]|发送|发[畀俾比给]|[删刪]除|[删刪][咗了掉走]|预约|订[位枱台票]"
        r"|放入|放到|放落|(?:帮我|同我|替我)(?:加|记|写|存|设|订|发|[删刪]|放)"
    ),
    "act": re.compile(
        r"打开|开[咗了启个個下]|播放|播[首歌返下啲嚟]|停[止咗了低下]|启动|暂停"
        r"|跳[去到过過]|转[去到歌台]|(?:帮我|同我|替我)(?:开|播|停|转)"
    ),
    "search": re.compile(r"搜|查|上网|网上|网站|google|找|搵", re.IGNORECASE),
}


def is_question(text: str) -> bool:
    """Whether *text* has the shape of a question."""
    return bool(_QUESTION.search(fold(text)))


def only_asks(text: str, about: str) -> bool:
    """Whether *text* is a question that does not ask for *about*.

    *about* is "keep" (save, add or send something), "act" (open or start
    something) or "search" (look something up online).
    """
    return bool(_QUESTION.search(fold(text))) and not asks_for(text, about)


def asks_for(text: str, about: str) -> bool:
    """Whether *text* has a word that asks for *about*, as in ``only_asks``."""
    return bool(_WANTS[about].search(fold(text)))


__all__ = [
    "acknowledgement",
    "asks",
    "asks_for",
    "claims_action",
    "claims_change",
    "fold",
    "is_question",
    "match_command",
    "match_open",
    "match_time_question",
    "names_a_file",
    "only_asks",
]
