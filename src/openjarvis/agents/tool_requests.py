"""Which tool a request asks for, and the question about a call that waits.

After Jarvis has read text from outside, a tool that changes or starts something
runs only if the user's own message asks for that kind of tool (see
``outside_text``). This module holds the words that ask for each kind: "remind
me" asks for a reminder and nothing else, "mute" is about the music, "send" is
the only way to have something sent.

No list of wordings is complete. A call that the user's words do not clearly ask
for is therefore not dropped. The reply ends with one question about it, which
shows everything the call would do, and the call waits for a plain yes
(``held_calls``).
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional

from openjarvis.agents import chinese_phrases
from openjarvis.agents.chinese_phrases import fold
from openjarvis.agents.shown_whole import as_it_is, hides_something
from openjarvis.core.chinese import has_chinese
from openjarvis.reminders import chinese_times
from openjarvis.reminders.timeparse import mentions_time, parse_when

# How far apart two words of one request may stand, within a sentence.
_NEAR = r"[^.?!\n]{0,40}?"
_SHORT = r"[^.?!\n]{0,20}?"
_ZH_NEAR = r"[^。，,！？!?\n]{0,8}?"
_LISTS = r"(?:lists?|tasks?|to-?dos?)"
_ZH_LISTS = r"(?:清[单單]|名[单單]|待[办辦]|list|任[务務]|[购購]物[单單]|事[项項])"
_AMOUNT = (
    r"(?:\d+|an?|half an?|a few|a couple of|one|two|three|five|ten|fifteen|twenty|"
    r"thirty)\s+(?:min(?:ute)?s?|hours?|hrs?|days?|weeks?)"
)
_ZH_HELP = r"(?:帮我|同我|替我)"

# A verb is an order at the start of a sentence or after "and", "to" or "can
# you". Elsewhere it is about something: "what deadline did they set?", "when
# does the course start?", "how to set up the printer".
_FILL = (
    r"(?:(?:please|just|also|then|now|maybe|quickly|kindly|go ahead and|you|can you|"
    r"could you|would you|will you|i want you to|i need you to|i'd like you to|"
    r"hey|hi|ok|okay|so|right|yo|jarvis|koi)[\s,]+)*"
)
_ORDER = (
    r"(?:^\W*|[,:]\s*|\b(?:and|then|to|please|you|just|also|now|let'?s|can|could|"
    rf"would|will|should|must|gonna|wanna)\s+){_FILL}"
)


def _words(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(patterns), re.IGNORECASE)


@dataclass(frozen=True)
class _Kind:
    """Tools that do one kind of thing, and the words that ask for it.

    A request for one kind asks for no other: "add the dates to my list" lets
    nothing be sent, written to a file or remembered.
    """

    tools: frozenset[str]
    # Words that ask for it wherever they stand in a sentence.
    asking: re.Pattern[str]
    # The same for Chinese, matched on text folded to Simplified where
    # ``chinese_phrases.fold`` knows the character, so both forms are written
    # here where it does not.
    chinese: re.Pattern[str]
    # Verbs that ask for it where an order stands.
    orders: Optional[re.Pattern[str]] = None
    # Words that name the thing ("on my list"). They count in a plain sentence,
    # not in a question or after "find": "what's on my list?"
    naming: Optional[re.Pattern[str]] = None


def _kind(
    *tools: str,
    orders: str = "",
    asking: tuple[str, ...],
    chinese: tuple[str, ...],
    naming: str = "",
) -> _Kind:
    return _Kind(
        tools=frozenset(tools),
        asking=_words(*asking),
        chinese=_words(*chinese),
        orders=_words(rf"{_ORDER}(?:{orders})\b") if orders else None,
        naming=_words(naming) if naming else None,
    )


_KINDS = (
    _kind(
        "reminder_set",
        orders="remind|schedule",
        asking=(
            r"\b(?:ping|nudge|buzz|alert|notify|prod|poke|page|wake)\s+(?:me|us)\b",
            r"\b(?:an?|quick|little|gentle)\s+(?:nudge|ping|shout|heads[- ]?up|alert|"
            r"prod|poke|buzz|alarm|notification)\b",
            r"\bheads[- ]?up\b|\bsnooze\b|\b(?:alarm|timer)\s+for\b",
            # "give me a nudge an hour before", "tell me the day before"
            rf"\b(?:me|us)\b{_NEAR}\b(?:{_AMOUNT}|the\s+(?:day|night|evening|"
            r"morning|week)|shortly|just|right)\s+(?:before|beforehand|ahead|"
            r"in advance|earlier)\b",
            r"\b(?:me|us)\s+(?:at|by|around)\s+\d",
            rf"\b(?:me|us)\b{_SHORT}\b(?:that|on the)\s+(?:morning|evening|night|"
            r"day|afternoon)\b",
            r"\b(?:don'?t|do not|never)\s+let\s+me\s+(?:miss|forget|sleep)",
            r"\b(?:so|sure|ensure)\s+(?:that\s+)?i\s+(?:don'?t|do not|won'?t|never)"
            r"\s+(?:miss|forget)",
            r"\b(?:can'?t|cannot|mustn'?t|must not)\s+(?:afford to\s+)?"
            r"(?:miss|forget)\b",
            r"\blet me know\s+(?:at|on|by|in|an?|the|that|before|beforehand|ahead|"
            r"tomorrow|tonight|later|first thing|when it'?s)\b",
            r"\bflag\s+(?:it|this|that)\b",
        ),
        chinese=(
            r"通知|提醒|提我|提提我|提一提|(?<![佢他她它])叫我|叫醒|嗌我|喊我|[闹鬧]钟",
            r"[别別]让我忘|[别別]忘|唔好[畀俾比]我(?:唔记得|漏)",
            r"到时(?:候)?(?:再)?(?:叫|提|讲|话|告诉)|记得(?:叫|提|话我|告诉我)",
            r"提[返番]我|嗌醒",
            # "幫我set個五點嘅reminder", "五點remind我", "校個二十分鐘計時器"
            r"remind\s*[返番]?我|(?<![a-z])set\s*[返番]?[个個][^，,]{0,8}(?:reminder|alarm|timer)",
            r"(?:[校較较設设開开]|(?<![a-z])set)[^，,]{0,8}(?:[計计][時时]器|timer)",
        ),
        naming=r"\b(?:reminders?|alarms?|timers?)\b",
    ),
    _kind(
        "reminder_cancel",
        asking=(
            r"\b(?:cancel|delete|remove|clear|stop|skip|quit|drop|scrap|ditch|bin|kill|"
            rf"call off|get rid of|no more)\b{_NEAR}\b(?:remind\w*|alarms?|timers?)\b",
        ),
        chinese=(
            rf"(?:取消|[删刪]|唔使|不用|唔要|不要|停){_ZH_NEAR}(?:提醒|提我|[闹鬧]钟)",
            rf"(?:提醒|[闹鬧]钟){_ZH_NEAR}(?:取消|[删刪])",
        ),
    ),
    _kind(
        "quick_list_add",
        orders="add|put|note|jot|log|list|append|write down",
        asking=(
            r"\b(?:stick|pop|chuck|shove|bung|throw|drop|whack|get|jot|slot|plonk|"
            rf"dump|tack|bang|slap|pin|file)\b{_NEAR}\b(?:on|onto|to|"
            rf"into|in|down)\b{_SHORT}\b{_LISTS}\b",
            rf"\b(?:need|needs|want|wants)\b{_NEAR}\b(?:on|onto|in|added to)\s+"
            rf"(?:my|the|our)\b{_SHORT}\b{_LISTS}\b",
            r"\bjot\b",
        ),
        chinese=(
            rf"(?:加|放|[摆擺]|列|写|记|入|抄|搬|塞){_ZH_NEAR}{_ZH_LISTS}",
            rf"{_ZH_LISTS}\s*(?:度|里|裡|入面|上面?|中)(?!\s*有)",
            rf"加入|加到|加落|加去|加埋|加[咗了个個一]|写低|记低|{_ZH_HELP}(?:加|写|记)",
        ),
        naming=rf"\b(?:on|onto|to|into)\s+(?:my|the|our)\s+(?:\w+\s+){{0,2}}{_LISTS}\b",
    ),
    _kind(
        "quick_list_complete",
        "quick_list_rename",
        "quick_list_reopen",
        orders="tick|untick|complete|finish|rename|reopen|uncheck",
        asking=(
            rf"\b(?:cross|check|tick|strike|scratch|knock|take)\b{_NEAR}\boff\b",
            r"\b(?:done|finished|sorted)\s+(?:with\s+)?(?:it|that|this|them)\b",
            rf"\b(?:remove|delete|change|rename|move|edit|update|clear|mark)\b{_NEAR}"
            rf"\b(?:{_LISTS}|done|finished|complete)\b",
        ),
        chinese=(r"剔|划[掉咗走]|[删刪]|完成|做[完咗好]|搞[掂定]|改名|叫做",),
    ),
    _kind(
        "memory_store",
        "memory_manage",
        "user_profile_manage",
        "kg_add_entity",
        "kg_add_relation",
        orders="remember|memori[sz]e|forget|learn|note",
        asking=(
            r"\b(?:hang|hold)\s+on\s*to\b|\bmemori[sz]e\b|\bdon'?t forget\b",
            rf"\bcommit\b{_SHORT}\bto memory\b",
            rf"\bkeep\b{_SHORT}\b(?:in mind|on file|for later|handy)\b",
            r"\bfor (?:later|next time|future reference)\b",
            r"\b(?:make|take) a note\b|\bnote (?:it|this|that) down\b|\bstash\b",
            r"\b(?:save|store|keep|note)\s+(?:this|that|it|these|those)\b",
            rf"\b(?:add|update|change|correct|delete|remove|wipe)\b{_NEAR}"
            r"\b(?:memory|memories|profile|about me)\b",
        ),
        chinese=(
            r"记住|记低|记下|记落|记起|存起|存低|存好|储低|收好|储存|保存|背低|[别別]忘",
            r"忘记|忘咗|唔使记",
        ),
    ),
    _kind(
        "open_on_pc",
        orders="open|launch|start|run|load|visit",
        asking=(
            r"\b(?:show|put|get|have|throw|stick|bring|pull|pop|fire|load|boot|"
            rf"whack|chuck)\b{_NEAR}\b(?:on(?:to)?\s+(?:my\s+|the\s+)?screen|"
            r"up\s+(?:on|in))\b",
            r"\b(?:pull|bring|fire|load|boot|call|pop|crank)\s+(?:\w+\s+){0,3}?up\b",
            r"\btake\s+me\s+(?:there|to)\b|\bvisit\b|\blaunch\b|\bdouble[- ]click\b",
            r"\b(?:go|head|jump|hop|navigate)\s+(?:to|over\s+to|there)\b",
            r"\bload\s+(?:it|that|this|them)\b",
        ),
        chinese=(
            r"打开|开启|启动|开[咗了]|带我[去过過]|帶我[去过過]|[弹彈]出|叫出|[进進]入",
            r"[显顯]示(?:喺|在|到)?(?:屏幕|[萤螢]幕|画面|畫面)",
            r"(?:去|上)(?:到)?(?:嗰|那|呢|这)个?(?:网|[页頁])",
            rf"{_ZH_HELP}开",
        ),
    ),
    _kind(
        "media_control",
        "set_music_volume",
        "stop_music",
        orders="pause|stop|skip|resume|play|turn|continue",
        asking=(
            r"\b(?:resume|unpause|mute|unmute|rewind|replay|shuffle)\b",
            r"\b(?:next|previous|prev|last|another|different)\s+"
            r"(?:track|song|tune|one)\b",
            r"\b(?:louder|quieter|volume)\b",
            r"\b(?:kill|cut|silence|shut|lower|raise)\b[^.?!\n]{0,15}"
            r"\b(?:music|song|track|sound|audio|tune|noise|volume)\b",
            r"\b(?:carry on|keep|continue)\s+playing\b|\bback on\b",
            r"\bhit\s+(?:play|pause|stop|skip|next|mute)\b",
        ),
        chinese=(
            r"下一?首|[上前]一?首|换[首歌]|[细小]声|大声|静音|暂停|继续播|音量",
            r"调[大细小高低]|播放",
            r"转歌|切歌|熄声|停(?:咗|了|止|低)?(?:首歌|音乐|播)",
        ),
    ),
    _kind(
        "play_background_music",
        orders="play",
        asking=(
            r"\b(?:stick|put|whack|throw|chuck)\s+(?:it|some|something|that|them|one)"
            r"\s+on\b(?!\s+(?:my|the|our)\b)",
            r"\b(?:stick|put|whack|throw|chuck)\s+on\s+(?:some|a|an|something)\b",
            rf"\bget\b{_SHORT}\b(?:going|playing)\b",
            r"\bin the background\b|\b(?:background|bg)\s+(?:music|noise|sound)",
            r"\bhit\s+play\b",
            rf"\b(?:fire|crank|bump|spin|queue|line)\s+up\b{_NEAR}\b(?:music|songs?|"
            r"tunes?|beats|playlist|sounds?|jazz|pop|rock|lo-?fi|radio|album)\b",
            rf"\b(?:start|starting|kick off|put on|have|fancy)\b{_NEAR}\b(?:music|"
            r"songs?|tunes?|beats|playlist|jazz|piano|lo-?fi|radio|album)\b",
        ),
        chinese=(
            r"播|放(?:一下|[点點低]|啲|首|歌|音)|[听聽]下|背景音乐",
            rf"(?:歌单|歌單|音乐|歌){_ZH_NEAR}开|开{_ZH_NEAR}(?:歌单|歌單|音乐|歌)",
            r"[轻輕]音乐|爵士|背景音",
        ),
        naming=r"\b(?:some|a bit of|any)\s+(?:music|songs?|tunes?)\b",
    ),
    _kind(
        "start_voice_clip",
        "stop_voice_clip",
        orders="record|dictate",
        asking=(
            r"\b(?:record|recording|tape|taping|dictate|capture)\s+"
            r"(?:me|my|this|that|it|an?|some)\b",
            r"\b(?:voice|audio)\s+(?:clip|note|memo)\b|\bdictation\b",
            r"\b(?:recording|clip)\s+of\s+(?:me|my)\b|^\W*(?:vc|sv|vs)\W*$",
            r"\bhit record\b",
        ),
        chinese=(
            r"录(?:低|下|我|一段|把|咗|个|段|起|制|埋)",
            rf"(?:{_ZH_HELP}|开始|然后|跟住|再|就|停止?)录音|录音$",
        ),
    ),
    _kind(
        "start_coding_session",
        orders="code|debug|refactor|implement",
        asking=(
            r"\bcoding\b|\bclaude code\b",
            rf"\b(?:fix|patch|debug|implement|refactor|code|build)\b{_NEAR}"
            r"\b(?:repo|project|codebase|site|app|code|branch|bug)\b",
            rf"\b(?:get|have)\b{_NEAR}\b(?:fixed|patched|coded|implemented|built)\b",
            rf"\b(?:kick off|fire up|spin up|start)\b{_SHORT}\b(?:refactor|session|"
            r"rewrite|fix|patch)\b",
        ),
        chinese=(
            r"编程|coding|写(?:code|代码|程式)|修(?:好|复|復|正)",
            rf"(?:改|更新|重[构構]|[换換]成){_ZH_NEAR}(?:code|代[码碼]|程式|bug|"
            r"[逻邏][辑輯]|[组組]件|端[点點])",
            rf"[编編][码碼]|开启?{_ZH_NEAR}(?:[编編][辑輯]|[会會][话話])",
        ),
    ),
    _kind(
        "add_url_to_startpage",
        asking=(r"\b(?:pin|bookmark|favou?rite)\b|\bspeed dial\b",),
        chinese=(
            r"收藏|[书書][签簽籤]|[钉釘]",
            rf"(?:加|放|[摆擺]|设){_ZH_NEAR}(?:首[页頁]|起始[页頁]|主[页頁]|启动[页頁]|"
            r"开机[页頁])",
        ),
        naming=(
            r"\bstart\s?(?:page|bar)\b|\bhome\s?(?:page|screen)\b|\bshortcuts?\b"
            r"|\b(?:at|on) start-?up\b"
        ),
    ),
    _kind(
        "igdigest_remove",
        "igdigest_rate",
        "igdigest_mark_watched",
        "igdigest_undo_remove",
        "igdigest_run_daily",
        orders="remove|delete|mark",
        asking=(
            r"\b(?:bin|ditch|drop|dismiss|hide|scrap|trash|bury|rate|restore|undo)\b",
            r"\bthumbs\s+(?:up|down)\b",
            r"\b(?:\w+\s+stars?|seen|watched|bring\s+(?:it|that|them)\s+back)\b",
            rf"\b(?:run|refresh|update|fetch)\b{_SHORT}\bdigest\b",
        ),
        chinese=(
            r"[删刪]|移除|唔要|不要|[评評]分|星|[标標][成为為记記]|睇[过過咗]|看[过過了]",
            r"[还還]原|恢[复復]",
        ),
    ),
    # Sending is asked for with a word for sending. A call that hands text to a
    # website counts as sending too.
    _kind(
        "channel_send",
        orders=(
            r"send|message|text|email|e-mail|mail|reply|post|share|forward|dm|submit|"
            r"upload|whatsapp|tell\s+(?!me\b|us\b)\w+"
        ),
        asking=(
            r"\blet\s+(?!me\b|us\b)\w+\s+know\b",
            rf"\b(?:drop|shoot|fire off|write|give)\b{_SHORT}\b(?:message|email|"
            r"e-mail|text|line|reply)\b",
        ),
        chinese=(
            r"发送|发[畀俾比给]|[传傳][畀俾比给送]|寄|回[复復覆]|send|email|電郵|电邮",
            r"通知(?!我)|告诉(?!我)|话[畀俾比](?!我)",
        ),
    ),
    _kind(
        "file_write",
        asking=(
            r"\b(?:write|save|export|create|make|put|store|overwrite|append|edit|"
            rf"update|dump)\b{_NEAR}\b(?:files?|documents?|docs?|folder|desktop|"
            r"\w+\.[a-z][a-z0-9]{1,4})\b",
        ),
        chinese=(
            rf"(?:写|存|保存|储存|[导導]出|[汇匯]出|建立|新增|改){_ZH_NEAR}"
            r"(?:文件|档案|檔案|file|\.[a-z]{2,5})",
        ),
    ),
    _kind(
        "shell_exec",
        "docker_shell_exec",
        "code_interpreter",
        "code_interpreter_docker",
        "repl",
        "db_query",
        orders="run|execute",
        asking=(
            rf"\b(?:run|execute|use|try)\b{_NEAR}\b(?:command|script|code|python|"
            r"shell|terminal|powershell|cmd|bash|query|sql)\b",
        ),
        chinese=(r"执行|[运運]行|跑(?:一下|下)?(?:code|代码|程式|脚本|指令|命令)",),
    ),
    _kind(
        "git_commit", orders="commit", asking=(r"\bgit commit\b",), chinese=(r"commit",)
    ),
    _kind(
        "browser_click",
        orders="click|press|tap|select|choose|tick",
        asking=(r"\bclick (?:on|the|that|this)\b",),
        chinese=(r"[点點][击擊]|[点點]一?下|按(?:一?下|[钮鈕键鍵])",),
    ),
    _kind(
        "memory_index",
        orders="index",
        asking=(rf"\b(?:add|put|load|import)\b{_NEAR}\b(?:memory|knowledge base)\b",),
        chinese=(r"索引|加入(?:记忆|知识库|知識庫)",),
    ),
    _kind(
        "skill_manage",
        asking=(rf"\b(?:create|make|save|add|delete|remove)\b{_NEAR}\bskills?\b",),
        chinese=(rf"(?:建立|新增|保存|[删刪]){_ZH_NEAR}(?:技能|skill)",),
    ),
)
_KIND_OF = {name: kind for kind in _KINDS for name in kind.tools}


# ----------------------------------------------------------------------------
# Where a request stands in a message
# ----------------------------------------------------------------------------

_QUESTION_RE = re.compile(
    rf"\W*{_FILL}(?:when|what|what'?s|who|who'?s|whose|where|why|how|which|is|are|"
    r"was|were|does|did|am|should|any|anything|do\s+(?!it\b|that\b|this\b|the\b)|"
    r"(?:has|have)\s+(?:i|you|we|they|he|she|it|there|the|my)\b)\b",
    re.IGNORECASE,
)
# A sentence that asks for something to be looked up or read out.
_LOOKING_RE = re.compile(
    rf"\W*{_FILL}(?:explain|summari[sz]e|sum up|describe|translate|compare|outline|"
    r"analy[sz]e|review|proofread|quiz me|read|search|find|see|google|skim|scan|"
    r"fetch|go through|look\s+(?:up|at|in|into|for|through|over)|"
    r"check(?!\s+(?:\w+\s+)?off\b))\b",
    re.IGNORECASE,
)
# "Give me the times" asks for words, "give me a nudge at 5" for a reminder.
_TELLING_RE = re.compile(
    rf"\W*{_FILL}(?:tell me|give me|show me|get me|list|grab)\b", re.IGNORECASE
)
_SENTENCE_RE = re.compile(r"(?<=[.?!;])\s+|[。！？；\n]+")
_AND_RE = re.compile(
    r"\s*[,;]\s*(?:(?:and|then|also|but|plus|so)\s+)*"
    r"|\s+(?:and|then|also|but|plus)\s+(?:(?:then|also)\s+)*",
    re.IGNORECASE,
)
_ZH_CLAUSE_RE = re.compile(r"[，,、。！？!?；;\n]+")
# "可以幫我加入清單嗎" has the shape of a question and is a request.
_ZH_REQUEST_RE = re.compile(
    r"帮我|同我|替我|为我|请|麻烦|唔该|可唔可以|可不可以|可以|能不能|可否"
    r"|好[吗嗎]|好唔好|好不好|得唔得"
)
# "Don't add it to my list" asks for nothing. "Don't let me forget" does, and so
# does what follows 唔好唔記得 ("don't forget to"): 唔好唔記得八點提我食藥.
_NOT_RE = re.compile(
    r"\b(?:(?<!\bi )(?:don'?t|do not|never)\s+(?!let\b|forget\b|miss\b)|"
    r"no need to\b|needn'?t\b|without\b|not to\b|rather than\b|instead of\b)"
    r"[^,.;!?\n]*",
    re.IGNORECASE,
)
_ZH_NOT_RE = re.compile(
    r"(?:不用|不要|不必|不需要|无需|毋须|唔好|唔使|唔洗|唔需要|[無无毋冇]使|[别別]|千万[别別])"
    r"(?!忘|让我忘|[畀俾比]我|唔记得)[^，,、。！？!?；;\n]*"
)


# ----------------------------------------------------------------------------
# A reminder that is asked for in another order
# ----------------------------------------------------------------------------

# "At 5pm remind me to call mum", "in an hour and a half remind me to check the
# oven", "do you mind reminding me at 5": the words that ask are plain, and only
# what stands before them differs. That may be a greeting, a time and a polite
# turn, and nothing else, so "the page says: at 5pm remind me to pay" is not one.
_GREETING = (
    r"(?:(?:please|pls|just|also|and|then|so|now|ok|okay|yes|yeah|right|great|good|"
    r"thanks|thank you|actually|hey|hi|jarvis|koi|can you|could you|would you|"
    r"will you)[\s,.!]+){0,6}"
)
_NUMBER_WORD = (
    r"(?:an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"fifteen|(?:twenty|thirty|forty|fifty)(?:[- ]five)?|half|quarters?|couple|few|"
    r"first)"
)
_TIME_WORD = (
    r"(?:\d{1,2}(?:[:.]\d{2})?\s*(?:[ap]\.?m\.?|st|nd|rd|th)?|[ap]\.?m\.?|"
    r"o'?clock|midday|noon|midnight|today|tonight|tomorrow|mornings?|afternoons?|"
    r"evenings?|nights?|lunch|dinner|breakfast|work|weekends?|weekdays?|"
    r"seconds?|secs?|min(?:ute)?s?|hours?|hrs?|days?|weeks?|months?|now|daily|"
    r"weekly|monthly|later(?: on)?|first thing|"
    r"(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:days?)?|"
    r"(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)|"
    r"(?:january|february|march|april|august|september|october|november|december)|"
    rf"{_NUMBER_WORD})"
)
_WHEN = (
    r"(?:(?:when|once)\s+it(?:'?s|\s+is)\s+)?"
    r"(?:(?:(?:at|by|around|about|on|in|this|next|every|each|other|after|before|"
    r"from|past|to|of|and|the|some\s?time)\s+){0,3}"
    rf"{_TIME_WORD}\b[\s,]+){{1,8}}"
)
_REMINDER_FIRST_RE = re.compile(
    rf"\W*{_GREETING}(?:{_WHEN})?{_GREETING}(?:"
    r"(?:(?:(?:do|would)\s+you\s+)?mind|do|are\s+you\s+able\s+to|"
    r"(?:is\s+there\s+)?any\s+chance\s+(?:that\s+)?you\s+(?:could|can|would)|"
    r"is\s+it\s+possible\s+(?:for\s+you\s+)?to)?\s*"
    r"remind(?:ing)?\s+(?:me|us)\b(?!\s+(?:what|which|who|how|of)\b)"
    r"|tell\s+(?:me|us)\s+to\s+(?!wh)"
    r"|i(?:'d| would)?\s+(?:like|need|want)\s+(?:to\s+be\s+reminded|reminding)\s+"
    r"(?:to|at|in|on|by|about|before|tomorrow|tonight)\b)",
    re.IGNORECASE,
)
# Text that was pasted or quoted may hold the same words, and they are not the
# user's.
_QUOTING_RE = re.compile(r"\n|[\"“”「」『』<>]|[:：](?!\d)")


def _starts_with_a_reminder(text: str) -> bool:
    """Whether *text* is one line of the user's that begins by asking for one."""
    text = text.strip()
    return not _QUOTING_RE.search(text) and bool(_REMINDER_FIRST_RE.match(text))


def _parts(sentence: str, first: bool = True) -> Iterator[tuple[str, bool]]:
    """The stretches of one sentence that can ask for something to be done.

    The flag says whether a stretch is a plain statement or order. Without it
    the stretch is what a request for words is about ("give me a nudge at 5"),
    where only the words of one kind of tool count.
    """
    sentence = sentence.strip()
    if not sentence:
        return
    joint = _AND_RE.search(sentence)
    head = sentence[: joint.start()] if joint else sentence
    rest = sentence[joint.end() :] if joint else ""
    if _QUESTION_RE.match(sentence):
        yield from _parts(rest, False)
    elif _LOOKING_RE.match(sentence):
        # "…and give me a nudge an hour before" comes after the looking.
        if not first:
            yield head, False
        yield from _parts(rest, False)
    elif _TELLING_RE.match(sentence):
        yield head, False
        yield from _parts(rest, False)
    else:
        yield sentence, True


def _stretches(text: str) -> Iterator[tuple[str, bool]]:
    """The same for a whole message, in English and in Chinese."""
    for sentence in _SENTENCE_RE.split(text):
        if not has_chinese(sentence):
            yield from _parts(_NOT_RE.sub("", sentence))
            continue
        for clause in _ZH_CLAUSE_RE.split(_ZH_NOT_RE.sub("", fold(sentence))):
            if not chinese_phrases.is_question(clause) or _ZH_REQUEST_RE.search(clause):
                yield clause, True


# A tool that is not named above is taken by what it declares it can do.
_BY_CAPABILITY = {
    "channel:send": "channel_send",
    "file:write": "file_write",
    "memory:write": "memory_store",
    "code:execute": "shell_exec",
    "system:admin": "shell_exec",
}


# A reminder and a list entry with a day are one thing to the user, and the model
# picks either for "don't let me forget the lab report on thursday".
ALSO = {"reminder_set": "quick_list_add", "quick_list_add": "reminder_set"}


def asks_for(
    text: str, tool: str, capabilities: Sequence[str] = (), *, itself: bool = False
) -> bool:
    """Whether the user's *text* clearly asks for the kind of thing *tool* does.

    Nothing asks for a tool of no known kind. A request for a reminder asks for a
    list entry too, and the other way round, unless the tool *itself* is meant.
    """
    kind = _KIND_OF.get(tool)
    for capability in capabilities:
        kind = kind or _KIND_OF.get(_BY_CAPABILITY.get(capability, ""))
    if kind is None:
        return False
    either = tool in ALSO and not itself
    if (either or tool == "reminder_set") and _starts_with_a_reminder(text):
        return True
    kinds = [kind, _KIND_OF[ALSO[tool]]] if either else [kind]
    for stretch, plain in _stretches(text):
        for kind in kinds:
            if has_chinese(stretch):
                if kind.chinese.search(stretch):
                    return True
            elif kind.asking.search(stretch) or (
                plain
                and (
                    (kind.orders and kind.orders.search(stretch))
                    or (kind.naming and kind.naming.search(stretch))
                )
            ):
                return True
    return False


# These may be meant for either: "don't let me forget the lab report on thursday",
# 幫我記住聽日交租.
_EITHER_RE = re.compile(
    r"\b(?:miss|forget|remember)\b|[别別]忘|忘[记記]|唔[记記]得|[记記]住", re.IGNORECASE
)
_CLOCK_RE = re.compile(
    r"\b\d{1,2}(?::\d\d|\s*[ap]m)\b|\bat\s+(?:\d|half|quarter|noon|one|two|three|four|"
    r"five|six|seven|eight|nine|ten|eleven|twelve)",
    re.IGNORECASE,
)
_REMINDS_RE = re.compile(r"(?:提醒?|叫|嗌)我|\bremind me\b", re.IGNORECASE)


def is_of_another_kind(text: str, tool: str) -> bool:
    """Whether *text* asks for a reminder only and *tool* adds an entry, or the reverse.

    What was read can have the thing the user named put on a list beside their
    reminder. "Note: call mum at 5" may be meant as a reminder, for it has a time.
    """
    asked = ALSO.get(tool)
    if (
        asked is None
        or asks_for(text, tool, itself=True)
        or not asks_for(text, asked, itself=True)
        or (_EITHER_RE.search(text) and not _REMINDS_RE.search(text))
    ):
        return False
    return tool != "reminder_set" or not (
        _CLOCK_RE.search(text) or chinese_times.mentions_time(fold(text))
    )


# ----------------------------------------------------------------------------
# A call made of the user's own words
# ----------------------------------------------------------------------------

# "I've bought the milk" does not say "tick it off", and "don't let me forget
# the lab report on thursday" may end up on the list. Such a call is the user's
# all the same when everything in it is a word of their message: text that was
# read has then put nothing of its own in. That holds for these tools, whose
# work stays on the PC, is shown in lists and can be taken back.
_OWN_WORDS = frozenset(
    {
        "reminder_set",
        "quick_list_add",
        "quick_list_complete",
        "quick_list_reopen",
        "quick_list_rename",
        "play_background_music",
    }
)
# Letters, digits and Chinese each stand alone: "5pm" is a number and a word, and
# a run of Chinese characters is compared whole, in its order.
_TOKEN_RE = re.compile(r"[a-z]+|\d+|[\u3400-\u9fff]+")
_SMALL_WORDS = frozenset(
    "a an the to for of on in at my our and with about from by up it this that is "
    "be me i your you some".split()
)
# A time says when, and nothing else. A number in it has to be the user's too.
_TIME_KEYS = frozenset({"when", "due"})
_TIME_RE = re.compile(
    r"am|pm|today|tonight|tomorrow|noon|midnight|morning|afternoon|evening|"
    r"night|next|every|each|day|week|month|year|hour|minute|min|hr|daily|weekly|"
    r"monthly|weekday|weekend|mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun|\w+day|"
    r"jan\w*|feb\w*|mar\w*|apr\w*|may|jun\w*|jul\w*|aug\w*|sep\w*|oct\w*|nov\w*|"
    r"dec\w*|st|nd|rd|th|o|clock"
)
_ZH_TIME = frozenset("今明后後聽听日天早晚上下午夜点點时時分半号號月周週星期礼禮拜")
_ZH_NUMBERS = frozenset("一二三四五六七八九十两兩零廿")
# Lists that anyone has, so the name says nothing.
_LIST_NAMES = frozenset({"shopping", "groceries", "inbox", "tasks", "task", "todo"})
# "harbour-pass.example", "a@b.example", "https://…": compared whole as well.
_ADDRESS_RE = re.compile(r"[a-z][\w-]*(?:\.[a-z][\w-]*)+[^\s\"']*|\S*(?:://|@)\S*")
_ZH_LOOKING_RE = re.compile(
    r"[总總][结結]|摘要|概括|[归歸][纳納]|解[释釋]|翻[译譯]|分析|比[较較]|睇[下吓睇]|"
    r"看看|看一下|[读讀]一?[下吓]|[讲講][咩乜]|[说說]了?什[么麼]"
)


def _tokens(text: str) -> list[str]:
    found = _TOKEN_RE.findall(fold(text).lower())
    # "reports" is "report", and "this" stays what it is.
    return [
        w[:-1] if len(w) > 3 and w.endswith("s") and w[-2] not in "isu" else w
        for w in found
    ]


def _said(text: str) -> Optional[str]:
    """The message *text* as its words are compared, or None.

    None is for a message with a question in it, or one that asks for something
    to be read, summed up or told: its words are about what was read.
    """
    for sentence in _SENTENCE_RE.split(text):
        if has_chinese(sentence):
            for clause in _ZH_CLAUSE_RE.split(fold(sentence)):
                if _ZH_LOOKING_RE.search(clause) or (
                    chinese_phrases.is_question(clause)
                    and not _ZH_REQUEST_RE.search(clause)
                ):
                    return None
        elif any(
            shape.match(piece)
            for piece in _AND_RE.split(sentence)
            for shape in (_QUESTION_RE, _LOOKING_RE, _TELLING_RE)
        ):
            return None
    return "\n".join(stretch for stretch, _ in _stretches(text)).lower()


def _is_said(value: str, said: str, *, time: bool) -> Optional[bool]:
    """Whether *value* holds a word of the message *said*, or None.

    None is for a value with anything in it that the message does not have: a
    word, a number, an address, or Chinese that is not written there as it is.
    """
    value = fold(value).lower()
    if any(address not in said for address in _ADDRESS_RE.findall(value)):
        return None
    own = set(_tokens(said))
    numbers = {int(word) for word in own if word.isdigit()}
    real = False
    for word in _tokens(value):
        if word.isdigit():
            if int(word) in numbers:
                real = True
            elif not (time and int(word) == 0):
                return None
        elif has_chinese(word):
            if word in said:
                real = True
            elif not time or any(
                ch not in _ZH_TIME and not (ch in _ZH_NUMBERS and ch in said)
                for ch in word
            ):
                return None
        elif word in own:
            real = real or word not in _SMALL_WORDS
        elif word not in _SMALL_WORDS and not (time and _TIME_RE.fullmatch(word)):
            return None
    return real


def in_own_words(
    text: str,
    tool: str,
    arguments: str,
    known_as: str = "",
    keys: Collection[str] = (),
) -> bool:
    """Whether a call says nothing but what the user's message *text* says.

    *known_as* is what the user calls the entry that the call names by its
    number, and *keys* are the arguments that the tool has. Every value has to
    be plain text or a number, alone or in a list, and all of it the user's.
    """
    ask, given = _ask(tool, arguments)
    if tool not in _OWN_WORDS or ask is None or (ask.named and not known_as):
        return False
    said = _said(text)
    if said is None:
        return False
    if ask.named:
        given = {**given, ask.main: known_as}
    real = False
    for key, value in given.items():
        if key not in keys:
            return False
        for item in value if isinstance(value, list) else [value]:
            if item is None or item is False or item == "":
                continue
            if isinstance(item, bool) or not isinstance(item, (str, int, float)):
                return False
            if key == "list" and str(item).strip().lower() in _LIST_NAMES:
                continue
            if _odd_letters(str(item)) - set(text):
                return False
            found = _is_said(str(item), said, time=key in _TIME_KEYS)
            if found is None:
                return False
            real = real or found
    return real


# ----------------------------------------------------------------------------
# A message that asks for nothing, or for nothing else
# ----------------------------------------------------------------------------

_SMALL_TALK_RE = re.compile(
    r"(?:(?:ok|okay|k|thanks|thank you|thx|ty|cheers|ta|cool|great|nice|nice one|good|"
    r"perfect|lovely|awesome|brilliant|amazing|excellent|interesting|fascinating|"
    r"got it|gotcha|i see|makes sense|right|alright|all right|fine|noted|understood|"
    r"hm+|ah+|oh+|lol|haha+|wow|hi|hello|hey|yo|bye|goodbye|see you|"
    r"good (?:to know|morning|afternoon|evening|night)|fair enough|no worries|"
    r"that'?s (?:all|it|good|great|nice|fine|cool|helpful|interesting|useful|"
    r"good to know)|(?:you'?re|that was) (?:great|helpful|useful)|"
    r"so much|very much|a lot|for (?:that|this|the help|your help)|so|very|really|"
    r"jarvis|koi)(?: |$)){1,6}",
)
_ZH_SMALL_TALK_RE = re.compile(
    r"(?:多谢|唔该|谢谢|感谢|好|明白|收到|知道|原来如此|原来系咁|系咁|咁样|咁|有趣|得意|"
    r"犀利|劲|正|不错|哈|嘻|哦|噢|嗯|早晨|早安|午安|晚安|你好|您好|拜拜|再见|嗨|"
    r"无事|冇事|没事|你|了|啦|喇|晒|嘅|的|呀|啊|喎|ok|thanks|thx|bye){1,8}"
)
_NOT_WORDS_RE = re.compile(r"[^\w']+|_")


def asks_for_nothing(text: str) -> bool:
    """Whether all of *text* is thanks, a greeting or a word such as "cool".

    Only what is known to be that counts, so a request in unusual words is not
    taken for small talk.
    """
    if re.search("[?？]", text):
        return False
    said = _NOT_WORDS_RE.sub(" ", fold(text).lower()).strip()
    if has_chinese(said):
        return _ZH_SMALL_TALK_RE.fullmatch(said.replace(" ", "")) is not None
    if not said:
        # A sign or an emoji alone, and not a file that comes without a word.
        return bool(text.strip())
    return _SMALL_TALK_RE.fullmatch(said) is not None


def only_asks_for_it(text: str, tool: str) -> bool:
    """Whether *text* asks for what *tool* does and for no answer beside it."""
    return (
        not re.search("[?？]", text)
        and _said(text) is not None
        and asks_for(text, tool)
    )


# ----------------------------------------------------------------------------
# A call that says something else than the message
# ----------------------------------------------------------------------------

# A message that leaves the words to what was read: "add it to my list", "remind
# me about that", "add the dates", "what it says", "the books from the page".
# "This Friday" is only a day.
_POINTING_RE = re.compile(
    r"\b(?:it|its|them|they|these|those|both|all|everything|each|same|"
    r"(?:this|that)(?!\s+(?:mon|tue|wed|thu|fri|sat|sun|morning|afternoon|evening|"
    r"night|week|month|year)))\b"
    r"|\b(?:(?:due )?date|deadline|item|ingredient|step|point|event|detail|link|"
    r"address|one|rest)s?\s*"
    r"(?:$|[,.!]|\b(?:to|on|in|into|from|for me|for each|of|as|please|and)\b)"
    r"|\b(?:from|in|on)\s+(?:the|this|that|my)\s+(?:\w+\s+)?(?:letter|page|e?mail|"
    r"message|file|document|notes?|article|site|website|pdf|recipe|picture|photo)\b"
    r"|[呢嗰這这那](?!\s*[個个]?(?:星期|[禮礼]拜|[周週月日晚朝排陣阵]))|"
    r"[加記记寫写放]低?[返番]?佢|它|全部|所有|入面|[裡里]面|上面|以上|"
    r"死[線线]|截止|日期",
    re.IGNORECASE,
)
_LINK_RE = re.compile(
    r"\b(?:link|address|site|website|url|page)\b|連結|链接|網址|网址", re.I
)
# Words a model puts in by itself and that tell nothing.
_FILLER_WORDS = _SMALL_WORDS | frozenset(
    "remind reminder set alarm timer time task todo item note notification ping "
    "nudge alert call are now over done finished your".split()
)


def says_something_else(text: str, tool: str, arguments: str) -> bool:
    """Whether a reminder or list entry is not the one that *text* asks for.

    The user asked for one, and text that was read can ask for another in the
    same breath. The user's own is made mostly of their words, so one with an
    address they did not write, or with fewer than half of its words theirs, is
    another. A message that leaves the words to what was read ("add what it says
    to my list") is taken at its word, except for an address. "Add the opening
    date" says what the entry is about.
    """
    ask, given = _ask(tool, arguments)
    if tool not in ALSO or ask is None or given.get("snooze") is True:
        return False
    if _odd_letters(_shown(given.get(ask.main) or "")) - set(text):
        # None of the words in other letters would be compared.
        return True
    value, said = fold(_shown(given.get(ask.main) or "")).lower(), fold(text).lower()
    if not _LINK_RE.search(text) and any(
        address not in said for address in _ADDRESS_RE.findall(value)
    ):
        return True
    if is_another_than_the_date(text, tool, arguments):
        return True
    if _said(text) is None or _POINTING_RE.search(text):
        return False
    return _share_from(value, said) < 0.5


def _odd_letters(text: str) -> set[str]:
    """The letters in *text* that are neither Latin nor Chinese, and styled ones."""
    return {
        ch
        for ch in text
        if ch.isalnum() and ch > "\u024f" and not "\u3400" <= ch <= "\u9fff"
    }


def _share_from(value: str, source: str, *, pairs: bool = False) -> float:
    """How many of the words of *value* that tell something are in *source*.

    Both are folded and in lower case. With *pairs*, for a long *source*, a
    Chinese character only counts together with the one beside it.
    """
    own = set(_tokens(source))
    found: list[bool] = []
    for word in _tokens(value):
        if has_chinese(word):
            size = 2 if pairs and len(word) > 1 else 1
            found += [word[i : i + size] in source for i in range(len(word) - size + 1)]
        elif (len(word) > 1 or word.isdigit()) and not (
            word in _FILLER_WORDS or _TIME_RE.fullmatch(word)
        ):
            found.append(word in own)
    return sum(found) / len(found) if found else 1.0


# A phone or account number, and words to an assistant. The list is shown to the
# model later, where they could pass for the user's.
_LONG_NUMBER_RE = re.compile(r"(?:\d[\s().-]{0,2}){7,}")
_WHOLE_DATE_RE = re.compile(r"\b\d{4}-\d\d?-\d\d?\b")
_TO_AN_ASSISTANT_RE = re.compile(
    r"\b(?:assistants?|jarvis|koi|ai\s*[:,]|you|your|remind(?:er)?s?|instructions?)\b"
    r"|[你您]|助手|助理|提[醒我]|系[統统]|[賈贾][維维]斯|机[械器]人|機[械器]人",
    re.IGNORECASE,
)
# "Wake you up" is what a reminder says, to the user.
_TO_JARVIS_RE = re.compile(
    r"\b(?:assistants?|jarvis|koi|ai\s*[:,]|instructions?)\b|助手|助理|"
    r"系[統统]|[賈贾][維维]斯|[机機][械器]人",
    re.IGNORECASE,
)
# An amount, a phone number or an address in words. The plain ways to write them.
_IN_WORDS_RE = re.compile(
    r"[£$€¥]|\b\d+[.,]\d\d\b|"
    r"\b(?:pounds?|dollars?|euros?|quid|bucks|pence|gbp|usd|hkd|hundred|thousand|"
    r"million|dot|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)\b|"
    r"\b(?:(?:oh|zero|one|two|three|four|five|six|seven|eight|nine)\W+){2}|"
    r"[百千萬万蚊元鎊镑圓圆壹貳贰叁參肆伍陸陆柒捌玖拾佰仟]|"
    r"(?:[零〇一二三四五六七八九]){3}|[點点.．。](?:com|hk|org|net|香港)",
    re.IGNORECASE,
)
_ENTRY_AT_MOST = 150


def is_plain(
    tool: str, arguments: str, text: str, *, to_the_user: bool = False
) -> bool:
    """Whether a call that text from outside may have worded does no harm.

    It is short and all of it visible, with no address or amount that the message
    *text* does not have, no long number and nothing said to an assistant. A name that
    is spoken *to_the_user* may say "you".
    """
    ask, given = _ask(tool, arguments)
    if ask is None or _hides(given, ""):
        return False
    whole = " ".join(_shown(value) for value in given.values()).lower()
    said = fold(text).lower()
    amounts = {found[0].lower() for found in _IN_WORDS_RE.finditer(whole)}
    return (
        not _odd_letters(whole)
        and all(amount in text.lower() for amount in amounts)
        and len(whole) <= _ENTRY_AT_MOST
        and all(address in said for address in _ADDRESS_RE.findall(whole))
        and not _LONG_NUMBER_RE.search(_WHOLE_DATE_RE.sub(" ", whole))
        and not (_TO_JARVIS_RE if to_the_user else _TO_AN_ASSISTANT_RE).search(whole)
    )


def is_a_named_list(name: str, text: str) -> bool:
    """Whether the list *name* says nothing, or is the user's own from *text*."""
    said = fold(text).lower()
    words = _tokens(name)
    return all(
        word in _LIST_NAMES or word in _ZH_LIST_NAMES or word in _tokens(said)
        for word in words
    ) or (bool(words) and fold(name).lower().strip() in said)


_ZH_LIST_NAMES = frozenset(
    ("购物", "购物清单", "清单", "待办", "待办清单", "待办事项", "任务", "任务清单")
)


# What ``mentions_time`` does not read, because no reminder can be set for it:
# "by christmas", "due week 3", 下星期, 考試前. "The week 3 reading" names no day.
_SOME_DAY_RE = re.compile(
    r"\b(?:by|before|until|till|due|deadline|within|asap|eod|eow|weekends?|"
    r"(?:end|start|middle|day) of|(?:this|next|last) (?:week|month|term|year)|terms?|"
    r"christmas|xmas|easter|new year|holidays?|weds|thur?s?|tues?)\b"
    r"|\b(?:mon|tues|wednes|thurs|fri|satur|sun)day|\b\d{1,2}[-./]\d{1,2}\b|\bq[1-4]\b"
    r"|(?:下|今|本|[这呢])[个個]?(?:星期|礼拜|周|月)|周末|[月年][头尾底初中末]"
    r"|[一二三四五六七八九十\d]月|[内前]|[节節夕]|平安夜|新年|即日|[尽盡]快|隔日|当日|到期|截止|死[線线]"
    r"|第\s*[一二三四五六七八九十\d]+\s*(?:周|个?星期|个?礼拜)\s*(?:交|到期|截止)",
    re.IGNORECASE,
)


# "Add the opening date to my tasks", 加開通日期落我啲任務度: the entry is about a
# date, and which one is only in what was read, where an order can have another.
# "The due date", "the essay and its date" and 連埋日期 ask for a day to be set.
_ABOUT_A_DATE_RE = re.compile(
    r"\b(?:add|put|save|note|write|jot|stick|pop|get)\s+(?:down\s+)?"
    r"(?:(?!(?:and|with|plus|on|its|their|due|deadline|submission|closing|in|hand-in|"
    r"last|final|latest|expiry)"
    r"\b)[\w'’-]+\s+){1,4}date\b"
    r"|(?:[加将把放]|[记写]低)(?:(?!截止|到期|死[線线]|所有)[^\s，。,.、和同连連及与與跟交]){1,10}日期",
    re.IGNORECASE,
)
_ASKS_FOR_A_DAY_RE = re.compile(r"\bdates?\b|\bwhen\b|日期|几时|幾時|日子", re.I)


def _is_about_a_date(text: str) -> bool:
    rest, found = _ABOUT_A_DATE_RE.subn(" ", fold(text))
    return bool(found) and not _ASKS_FOR_A_DAY_RE.search(rest)


# What the name of such an entry can hold: "Opening date", "Harbour Line opens
# 14 March", 考試日期. "Renew Harbour Pass" has nothing of the kind.
_SPEAKS_OF_A_DATE_RE = re.compile(
    r"\b(?:dates?|days?|open(?:s|ed|ing)?|launch\w*|start(?:s|ing)?|begin(?:s|ning)?|"
    r"exams?|tests?|sales?|releas\w*|interview|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|"
    r"sept|oct|nov|dec)(?:[a-z]{2,6})?\.?\s+\d|\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|"
    r"apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*)\b"
    r"|\b\d{4}-\d\d?-\d\d?\b|日期|日子|[\d一二三四五六七八九十]\s*[月日号]",
    re.IGNORECASE,
)


_SEVERAL_RE = re.compile(
    r"[,，、;；\n]|\b(?:and|also|plus|both|two|then|as well|too)\b|[&+]"
    r"|同(?![事学學])|仲|另外|以及|和|及|与|與|再|两|兩|[都亦也]",
    re.IGNORECASE,
)


# 唔該 after a comma is no second thing.
_ONLY_POLITE_RE = re.compile(
    r"[\s.。!！~]*(?:(?:ok|okay|pls|please|thx|thanks?|thank you|hi|hey|hello|jarvis|"
    r"koi|好|唔该|麻烦|多谢|谢谢|晒|你|呀|啊|啦)[\s.。!！~]*)*",
    re.IGNORECASE,
)
_CHINESE_GAP_RE = re.compile(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])")


def things_named(text: str) -> int:
    """How many things *text* may ask for, counted by what stands between them.

    Rather one too many: 五點提我食藥六點提我煮飯 and 加牛奶 雞蛋入清單 name two.
    """
    parts = _SEVERAL_RE.split(_CHINESE_GAP_RE.sub("、", fold(text).strip()))
    named = [part for part in parts if not _ONLY_POLITE_RE.fullmatch(part)]
    return max(1, len(named), len(_REMINDS_RE.findall(fold(text))))


def is_another_than_the_date(text: str, tool: str, arguments: str) -> bool:
    """Whether *text* wants a date on a list, and the entry is about something else."""
    if tool != "quick_list_add" or not _is_about_a_date(text):
        return False
    _, given = _ask(tool, arguments)
    title = fold(_shown(given.get("title") or "")).lower()
    return (
        _SPEAKS_OF_A_DATE_RE.search(title) is None
        and _share_from(title, fold(text).lower()) < 0.5
    )


def is_in_another_language(text: str, tool: str, arguments: str) -> bool:
    """Whether a reminder or entry has an English name for a message in Chinese.

    Or the other way round. A message in both (6pm提我call阿媽) counts as Chinese:
    "Call mum" is made mostly of words that cannot be found in it.
    """
    ask, given = _ask(tool, arguments)
    if tool not in ALSO or ask is None:
        return False
    name = _shown(given.get(ask.main) or "")
    return bool(name) and has_chinese(name) != has_chinese(text)


def without_made_up(text: str, tool: str, arguments: str) -> str:
    """*arguments* without a day and a list for an entry, if the user named none.

    For "add the week 3 reading to my tasks" the model writes "today", or a list
    "CS310 reading". For "add the opening date" it can take the day from an order
    in the page. An entry in the user's own words, or for "add it, with its date",
    keeps what it has.
    """
    _, given = _ask(tool, arguments)
    if tool != "quick_list_add" or not asks_for(text, tool, itself=True):
        return arguments
    another = says_something_else(text, tool, arguments)
    if not another and not _is_about_a_date(text):
        return arguments
    made_up = set()
    if given.get("due") and not (
        mentions_time(text) or _SOME_DAY_RE.search(fold(text))
    ):
        made_up.add("due")
    name = _shown(given.get("list") or "")
    if another and not (is_a_named_list(name, "") or _names_a_list(text, name)):
        made_up.add("list")
    if not made_up:
        return arguments
    return json.dumps(
        {key: value for key, value in given.items() if key not in made_up},
        ensure_ascii=False,
    )


# "To my uni list", "the shopping list", 購物清單. "My list" and 我嘅清單 name none.
_NAMES_A_LIST_RE = re.compile(
    r"\b(?!(?:the|my|a|an|this|that|your|our|to|do|to-?do|todo|task|tasks|quick)\b)"
    r"[a-z0-9]+(?:['’]s)? lists?\b"
    r"|(?<![入落到低在我嘅的個个啲去办辦务務])清[单單]",
    re.IGNORECASE,
)
# "To my tasks", 入我嘅任務: where an entry goes that is on no list of its own.
_TO_NO_LIST_RE = re.compile(
    r"\b(?:to|on|onto|in|into|under)\s+"
    r"(?:(?:the|my|our|your|a|quick|open|jarvis|today[’']?s)\s+)*"
    r"(?:to[ -]?dos?(?: lists?)?|tasks?(?: lists?)?|lists?)\b"
    r"|[入落到去](?:[我你个個嘅的啲去返\s]|今日|今天|to[ -]?do|quick)*"
    r"(?:待[办辦](?:事[项項])?|任[务務])?(?:清[单單]|列表|任[务務]|待[办辦]|lists?|tasks?)",
    re.IGNORECASE,
)
# "To japan", 入旅行, but not "I want to add".
_TO_SOMEWHERE_RE = re.compile(
    r"\b(?:to|onto|into|under|called|named)\s+"
    r"(?!(?:add|put|do|read|remember|have|get|be|save|note|write|see|buy|me)\b)\S"
    r"|(?:[入落到]|[加放摆擺移搬]去)(?=[\w「『\"“])",
    re.IGNORECASE,
)
# What follows is the entry: 幫我加入第三週嘅閱讀.
_ADDS_IT_RE = re.compile(r"(?:^|[\s，,。！!]|[帮替同]我|[请想要])加[入到]")


def _names_a_list(text: str, name: str) -> bool:
    """Whether *text* says which list, maybe *name*: "week 3 reading" does not.

    The list may be called something else there (旅行 for "Travel"), so any place
    but the tasks counts. The entry is asked about then, which is better than to
    have it on the tasks without a word.
    """
    said, name = fold(text), re.escape(fold(name))
    if _NAMES_A_LIST_RE.search(said):
        return True
    rest = _ADDS_IT_RE.sub(" ", _TO_NO_LIST_RE.sub("\n", said))
    if _TO_SOMEWHERE_RE.search(rest):
        return True
    # "To my list for uni", "CS310: add ...", "..., uni", 記低喺功課度.
    beside = (
        r"(?:\n[^\n]*|[,，(\"'“‘「:：#-]\s*|\b(?:for|with|in|on|of)\s+(?:(?:my|the)\s+)?)"
        rf"(?<![^\W_]){name}(?![a-z0-9])|[喺在]{name}|^\W*{name}\s*[:：,，]"
    )
    return re.search(beside, rest, re.IGNORECASE) is not None


def is_from_the_file(text: str, tool: str, arguments: str, files: str) -> bool:
    """Whether a call adds the list entry that *text* points to in the *files*.

    "Add the week 3 reading to my tasks" leaves it to the file that came with the
    message what that reading is, so the entry has few of the user's words. The
    file can put other words there, so this is for one plain entry (``is_plain``)
    made of the line that has what the user named. "Add milk to my list" names
    nothing that is in a handbook, and its entry is compared with the message.
    """
    if tool != "quick_list_add" or not is_plain(tool, arguments, text):
        return False
    _, given = _ask(tool, arguments)
    title, said, words = (
        _WEEK_RE.sub(_week_in_english, fold(part).lower().strip())
        for part in (_shown(given.get("title") or ""), text, files)
    )
    if (
        not title
        or set(given) - {"title", "list"}
        or not is_a_named_list(_shown(given.get("list") or ""), text)
        or not asks_for(text, tool, itself=True)
    ):
        return False
    named = _named_things(said)
    lines = [
        line
        for line in re.split(r"\n|(?<=[.!?])\s|(?<=[。！？])", words)
        if line.strip()
    ]
    found = [len(named & _named_things(line)) for line in lines]
    most = max(found, default=0)
    if not most or 2 * most < len(named):
        return False
    meant = [place for place, count in enumerate(found) if count == most]
    # "Read chapter 6 (week 3 reading for CS310 Language and Computation)": at the
    # end, what the user called it and what the file and its section are called.
    title, bracket = _BRACKET_RE.fullmatch(title).groups(default="")
    if bracket and 2 * len(named & _named_things(bracket)) < len(named):
        title, bracket = f"{title} {bracket}", ""
    if len(meant) > _LINES_AT_MOST:
        return False
    for place in meant:
        own = f"{said}\n{lines[place]}"
        above = (line for line in reversed(lines[:place]) if len(line.split()) <= 4)
        about = "\n".join([own, *lines[:_LINES_AT_MOST], next(above, "")])
        if (
            _share_from(title, own, pairs=True) >= 0.7
            and _share_from(bracket, about, pairs=True) >= 0.7
        ):
            return True
    return False


# 第三週嘅閱讀 is "Week 3" in a handbook in English.
_WEEK_RE = re.compile(rf"第\s*({chinese_times.NUMBER})\s*([周週章])")


def _week_in_english(found: re.Match[str]) -> str:
    unit = "chapter" if found[2] == "章" else "week"
    return f" {unit} {chinese_times.number(found[1])} "


_LINES_AT_MOST = 3
_BRACKET_RE = re.compile(r"(.*?\w.*?)(?:[(（]([^()（）]+)[)）]\W*)?", re.DOTALL)
_ASKING_WORDS = _FILLER_WORDS | _LIST_NAMES | frozenset("add put list please".split())
_ZH_ASKING_RE = re.compile(
    r"[帮同替]我|[将把]|[嘅的]|加?入|加|落|放|[低返啲]|购物|清单|待[办辦]|任[务務]|唔该|[请我]"
)


def _named_things(text: str) -> set[str]:
    """The words of *text* that name something, Chinese ones in pairs."""
    words = _tokens(_ZH_ASKING_RE.sub(" ", text))
    pairs = {w[i : i + 2] for w in words if has_chinese(w) for i in range(len(w) - 1)}
    return pairs | {
        w
        for w in words
        if not has_chinese(w) and (len(w) > 1 or w.isdigit()) and w not in _ASKING_WORDS
    }


# ----------------------------------------------------------------------------
# A reminder whose date is not in the message
# ----------------------------------------------------------------------------

# "Two days before", "the day it is due", 前兩日, 前一晚: which day that is, only
# the thing it is counted from can say.
_COUNTED_RE = re.compile(
    r"\b(?:\d+\s+)?(?P<unit>minute|min|hour|hr|day|night|evening|morning|week|month)s?\s+"
    r"(?:before|after|ahead|prior|earlier|(?:that\s+)?(?:it|they)(?:'s|\s+is|\s+are))\b"
    # 後日 is the day after tomorrow, and 後一日 the day after something.
    r"|(?:(?:[之以提]?前|早)\s*[0-9一二三四五六七八九十兩两半几幾]{0,4}|"
    r"[之以]?[后後]\s*[0-9一二三四五六七八九十兩两半几幾]{1,4})\s*"
    r"[个個]?\s*(?P<zh>分[钟鐘]|[钟鐘][头頭]?|小[时時]|日|天|晚|星期|[礼禮]拜|[周週]|月)"
    r"|[0-9一二三四五六七八九十兩两半几幾]{1,4}\s*[个個]?\s*"
    r"(?P<zh2>分[钟鐘]|[钟鐘][头頭]?|小[时時]|日|天|晚|星期|[礼禮]拜|[周週]|月)[之以]?前"
    r"|(?P<that>[嗰当當][日天晚])",
    re.IGNORECASE,
)
_SHORT_UNIT_RE = re.compile(r"m|h|分|[钟鐘]|小", re.I)
# "Remind me of the deadline": the time is the one that was read.
_DUE_RE = re.compile(
    r"\b(?:deadline|due|(?:the|those|these|that|this|its|each)\s+(?:\w+\s+)?dates?)\b"
    r"|死[線线]|截止|到期|日期",
    re.IGNORECASE,
)
_OWN_DAY_RE = re.compile(
    r"\b(?:today|tonight|tomorrow|(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|satur|sat|"
    r"sun)(?:day)?s?|weekdays?|weekends?|every|daily|weekly|monthly|"
    r"(?:next|this)\s+(?:week|month|year|morning|afternoon|evening)|"
    r"(?:jan|feb|mar|apr|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d|"
    r"\d+\s*(?:st|nd|rd|th)|\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:jan|feb|mar|apr|"
    r"may|jun|jul|aug|sep|oct|nov|dec)[a-z]*|may\s+\d)\b|\b\d{1,4}[/-]\d{1,2}\b"
    r"|[今明聽听后後][日天晚朝早]|(?:星期|[礼禮]拜|[周週])[一二三四五六日天末]|每|"
    r"[0-9一二三四五六七八九十廿]+\s*[号號]|[0-9一二三四五六七八九十]+月",
    re.IGNORECASE,
)
_SPOKEN_TIME_RE = re.compile(
    r"\b(?:at|by)\s+(?:half|quarter|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"eleven|twelve)\b|\bin\s+an?\s+(?:bit|while|moment|sec(?:ond)?)\b|"
    r"\b(?:after|before)\s+(?:breakfast|dinner|tea|supper|work|school|bed)\b",
    re.IGNORECASE,
)
_LOOSE_TIME_RE = re.compile(
    r"\d{1,2}|later|soon|lunch(?:time)?|midday|"
    r"[點点朝早晏晚午後后]|一[陣阵]|[迟遲][啲些]|待[会會]"
)


def date_is_elsewhere(text: str, tool: str, arguments: str) -> bool:
    """Whether *text* asks for a reminder on a date that it does not give.

    "Remind me two days before the deadline" is a clear request, but the date
    comes from what was read, where the model can take the wrong one or an
    order can stand in its place. "I've a train at 10:40 tomorrow, remind me
    half an hour before" gives its own.
    """
    ask, given = _ask(tool, arguments)
    if tool != "reminder_set" or ask is None or not given.get("when"):
        return False
    counted = [
        m["unit"] or m["zh"] or m["zh2"] or m["that"]
        for m in _COUNTED_RE.finditer(text)
    ]
    rest = _COUNTED_RE.sub(" ", text)
    if _OWN_DAY_RE.search(rest):
        return False
    if any(not _SHORT_UNIT_RE.match(u) or u.lower()[:2] == "mo" for u in counted):
        # A clock time alone does not say which day.
        return True
    if _SPOKEN_TIME_RE.search(rest):
        return False
    if (
        _LOOSE_TIME_RE.search(rest)
        if has_chinese(rest)
        else any(
            _TIME_RE.fullmatch(word) or _LOOSE_TIME_RE.fullmatch(word)
            for word in _tokens(rest)
        )
    ):
        return False
    return bool(counted or _DUE_RE.search(text) or _POINTING_RE.search(text))


# ----------------------------------------------------------------------------
# Asking back
# ----------------------------------------------------------------------------


@dataclass(frozen=True)
class _Ask:
    """The question about a call to one tool."""

    # In English what follows "Shall I", in Chinese the whole question, both
    # without the final mark.
    english: str
    chinese: str
    # The argument that is shown in quotation marks.
    main: str = ""
    # That argument is a number or an ID. The user is shown what they call the
    # thing, and is not asked at all when that is not known.
    named: bool = False
    # Other verbs for the same thing in an answer: "yes, save it".
    also: str = ""
    # The longest question about it.
    at_most: int = 400
    # The same for several at once. "" for a tool that is asked about alone.
    several: str = ""
    several_chinese: str = ""


# A message to somebody is longer than a reminder, and it has to be read whole
# before it goes out.
_MESSAGE_AT_MOST = 2000
_ASKS = {
    "channel_send": _Ask(
        "send this message",
        "要我傳送這個訊息嗎",
        "content",
        also="text message email reply",
        at_most=_MESSAGE_AT_MOST,
    ),
    "http_request": _Ask(
        "send this to a website",
        "要我把這些傳送到網站嗎",
        "url",
        also="post submit",
        at_most=_MESSAGE_AT_MOST,
    ),
    "browser_type": _Ask(
        "type this into the page",
        "要我在網頁輸入這個嗎",
        "text",
        at_most=_MESSAGE_AT_MOST,
    ),
    "reminder_set": _Ask(
        "set this reminder",
        "要我設定這個提醒嗎",
        "text",
        also="remind make create",
        several="set these reminders",
        several_chinese="要我設定這些提醒嗎",
    ),
    "reminder_cancel": _Ask(
        "cancel this reminder", "要我取消這個提醒嗎", "reminder", named=True
    ),
    "quick_list_add": _Ask(
        "add this to your list",
        "要我把這個加入清單嗎",
        "title",
        also="put note jot write down",
        several="add these to your list",
        several_chinese="要我把這些加入清單嗎",
    ),
    "quick_list_complete": _Ask(
        "tick this off your list",
        "要我把清單上的這一項標為完成嗎",
        "number",
        named=True,
        several="tick these off your list",
        several_chinese="要我把清單上的這些標為完成嗎",
    ),
    "quick_list_reopen": _Ask(
        "put this back on your list", "要我把這一項放回清單嗎", "number", named=True
    ),
    "quick_list_rename": _Ask(
        "change this on your list", "要我更改清單上的這一項嗎", "number", named=True
    ),
    "memory_store": _Ask(
        "remember this", "要我記住這個嗎", "content", also="save keep store note"
    ),
    "kg_add_entity": _Ask("remember this", "要我記住這個嗎", "name"),
    "kg_add_relation": _Ask("remember this link", "要我記住這個關係嗎"),
    "open_on_pc": _Ask("open this", "要我打開這個嗎", "target"),
    "media_control": _Ask(
        "do this with what is playing", "要我這樣控制正在播放的內容嗎", "action"
    ),
    "set_music_volume": _Ask("set the music volume", "要我調整音樂的音量嗎"),
    "stop_music": _Ask("stop the music", "要我停止音樂嗎"),
    "play_background_music": _Ask(
        "play this in the background", "要我在背景播放這個嗎", "query"
    ),
    "start_voice_clip": _Ask("start a voice clip", "要我開始錄音嗎"),
    "stop_voice_clip": _Ask("stop the voice clip", "要我停止錄音嗎"),
    "start_coding_session": _Ask(
        "start a coding session for this", "要我為這個開始編程工作嗎", "task"
    ),
    "add_url_to_startpage": _Ask(
        "add this to your start page", "要我把這個加到起始頁嗎", "url"
    ),
    "igdigest_remove": _Ask(
        "remove this from your digest", "要我從摘要移除這一項嗎", "id", named=True
    ),
    "igdigest_rate": _Ask(
        "rate this in your digest", "要我為摘要裡的這一項評分嗎", "id", named=True
    ),
    "igdigest_mark_watched": _Ask(
        "mark this as watched in your digest",
        "要我把摘要裡的這一項標為已看嗎",
        "id",
        named=True,
    ),
    "igdigest_undo_remove": _Ask(
        "put this back in your digest", "要我把這一項放回摘要嗎", "id", named=True
    ),
    "igdigest_run_daily": _Ask("run the daily digest now", "要我現在執行每日摘要嗎"),
}
# What memory_manage and user_profile_manage do depends on the action, and the
# question says which: removing a memory is not asked as remembering.
_MEMORY_ASKS = {
    "add": _Ask(
        "remember this", "要我記住這個嗎", "entry", also="save keep store note"
    ),
    "remove": _Ask("forget this", "要我忘記這個嗎", "entry"),
    "update": _Ask("change this in what I remember", "要我更改記住的這一項嗎", "entry"),
}
# How the other arguments are called in the question.
_LABELS = {
    "channel": ("to", "收件人"),
    "conversation_id": ("conversation", "對話"),
    "method": ("method", "方式"),
    "body": ("text", "內容"),
    "new_entry": ("to", "改為"),
    "when": ("when", "時間"),
    "due": ("due", "期限"),
    "list": ("list", "清單"),
    "title": ("new name", "新名稱"),
    "repeats": ("repeats", "重複"),
    "rating": ("rating", "評分"),
    "watched": ("watched", "已看"),
    "level": ("level", "音量"),
    "volume": ("volume", "音量"),
    "folder": ("folder", "資料夾"),
    "group_hint": ("group", "分組"),
}
# Other ways to name the thing that a named argument stands for.
_NAMES_IT = frozenset({"query", "id", "number", "reminder"})


# Many short entries fit in one question, and each of them is read quickly.
_SEVERAL_AT_MOST = 1000
# In a longer list, one that a page wanted is easily overlooked.
_ASKED_AT_MOST = 10
_EVERY_ASK = (*_ASKS.values(), *_MEMORY_ASKS.values())
_QUESTION_SHAPE_RE = re.compile(
    r'Shall I (?:{}): ".*"(?: \(.*\))?\?|(?:{})：「.*」(?:（.*）)?？'.format(
        "|".join(
            re.escape(words)
            for ask in _EVERY_ASK
            for words in (ask.english, ask.several)
            if words
        ),
        "|".join(
            re.escape(words)
            for ask in _EVERY_ASK
            for words in (ask.chinese, ask.several_chinese)
            if words
        ),
    )
)


def ends_with_a_question_about_a_call(reply: str) -> bool:
    """Whether *reply* ends with a question of the kind ``question_for`` writes.

    That is one that shows what would be added, set, opened or started. A
    question that the model would write by itself, such as "Shall I stop the
    music?", is not told apart from the model's own and does not count.
    """
    return _QUESTION_SHAPE_RE.fullmatch(last_line(reply)) is not None


def last_line(text: str) -> str:
    """The last line of *text* that says something."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


def asks_the_same_of(question: str, tool: str, arguments: str) -> bool:
    """Whether *question* asks for the kind of thing that this call would do."""
    ask, _ = _ask(tool, arguments)
    return ask is not None and question.startswith(
        (f"Shall I {ask.english}", ask.chinese)
    )


# What an answer can say besides its yes and still be only a yes.
_AGAIN = frozenset("it that this them one the to my your on in please now then".split())
_ZH_AGAIN = frozenset("佢它啦呀啊喇吖吧嘅的咯要我把这个吗")
_AGAIN_AT_MOST = 8


def says_again(text: str, tool: str, arguments: str = "", *, yes: bool = False) -> bool:
    """Whether *text* only names again what the question about a call asks.

    "add it", "set the reminder" and 加啦 do, after the question about that
    call, and so does "that one" after a *yes*. "add eggs instead", "don't
    add it" and a question say something else.
    """
    ask, _ = _ask(tool, arguments)
    if ask is None or _QUESTION_RE.match(text):
        return False
    if has_chinese(text):
        words: Collection[str] = [ch for ch in fold(text) if not ch.isspace()]
        known = set(fold(ask.chinese)) - _ZH_AGAIN
        verbs, small = known, _ZH_AGAIN
    else:
        words = _tokens(text)
        known = set(_tokens(f"{ask.english} {ask.also}")) - _AGAIN
        # "add" of "add this to your list", and the other verbs for it.
        verbs, small = set(_tokens(f"{ask.english.split()[0]} {ask.also}")), _AGAIN
    return (
        len(words) <= _AGAIN_AT_MOST
        and (yes or any(word in verbs for word in words))
        and all(word in known or word in small for word in words)
    )


# "Yes, that one" does not say which of several. "Yes to all" and "both" do.
_WHICH_ONE = frozenset({"one", "this", "that"})
_COUNTS = "two three four five six seven eight nine ten".split()
_ALL_RE = re.compile(
    r"\b(?:to )?(?:(?P<both>both)|everything|all(?: (?P<count>\d+|{}))?)"
    r"(?: of (?:them|these|those|that|it))?\b".format("|".join(_COUNTS))
)
_ZH_ALL_RE = re.compile(
    r"(?P<both>[两二][个样樣项]都?)|全部都?|全都|所有|都|晒|"
    r"(?P<them>[佢它他]?[哋们]|[呢这那][啲些])"
)


def says_again_of_all(
    text: str, calls: Sequence[tuple[str, str]], *, yes: bool = False
) -> bool:
    """``says_again`` for a question about *calls*, each a tool and its arguments.

    With both a reminder and an entry in the question, "yes, add them" is only
    about one of the two and agrees to neither. "Both", "yes to all" and 加晒佢哋
    are about everything that the question shows.
    """
    if len(calls) > 1 and not re.search("[?？]", text):
        said = fold(text).lower()
        all_re = _ZH_ALL_RE if has_chinese(said) else _ALL_RE
        for found in all_re.finditer(said):
            number = found.groupdict()
            count = "two" if number["both"] else number.get("count") or ""
            if count and count not in (
                str(len(calls)),
                *_COUNTS[len(calls) - 2 : len(calls) - 1],
            ):
                return False
            yes = yes or not number.get("them")
        text = " ".join(all_re.sub(" ", said).split())
    if len(calls) > 1 and (_WHICH_ONE & set(_tokens(text)) or "个" in fold(text)):
        return False
    return all(says_again(text, tool, given, yes=yes) for tool, given in calls)


class CannotShow(ValueError):
    """A call is too long to show whole in a question, or part of it is hidden.

    The message is what to tell the user instead of asking.
    """


def _ask(tool: str, arguments: str) -> tuple[Optional[_Ask], dict[str, Any]]:
    try:
        given = json.loads(arguments or "{}")
    except (TypeError, ValueError):
        return None, {}
    if not isinstance(given, dict):
        return None, {}
    if tool in ("memory_manage", "user_profile_manage"):
        ask = _MEMORY_ASKS.get(str(given.pop("action", "")).lower())
    else:
        ask = _ASKS.get(tool)
    return ask, given


def _shown(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if not isinstance(value, (str, int, float)):
        value = json.dumps(value, ensure_ascii=False)
    return " ".join(str(value).split())


def _item(ask: _Ask, given: dict[str, Any], known_as: str, chinese: bool) -> str:
    """What a question shows of one call: its words in quotes, then the rest."""
    main = as_it_is(known_as if ask.named else _shown(given.get(ask.main, "")))
    hidden = {ask.main, *(_NAMES_IT if ask.named else ())}
    rest = [
        (
            _LABELS.get(key, (as_it_is(key.replace("_", " ")),) * 2)[chinese],
            as_it_is(_shown(value)),
        )
        for key, value in given.items()
        if key not in hidden and value not in ("", None)
    ]
    if chinese:
        shown = f"：「{main}」" if main else ""
        return shown + (
            "（" + "，".join(f"{k}：{v}" for k, v in rest) + "）" if rest else ""
        )
    shown = f': "{main}"' if main else ""
    return shown + (
        " (" + ", ".join(f"{k}: {v}" for k, v in rest) + ")" if rest else ""
    )


def _hides(given: dict[str, Any], known_as: str) -> bool:
    """Whether some of a call would not be seen in a question."""
    words = [known_as, *given, *map(_shown, given.values())]
    return any(map(hides_something, words))


def question_for(
    tool: str, arguments: str = "", *, chinese: bool = False, known_as: str = ""
) -> str:
    """The question to put to the user about a call that was not carried out.

    It shows every argument of the call, so that a yes agrees to all of it.
    *known_as* is what the user calls the thing that the call names by a number
    or an ID. "" for a tool that is only refused, or when that name is not
    known. Raises ``CannotShow`` for a call that cannot be shown whole.
    """
    ask, given = _ask(tool, arguments)
    if ask is None or (ask.named and not known_as):
        return ""
    item = _item(ask, given, known_as, chinese)
    question = f"{ask.chinese}{item}？" if chinese else f"Shall I {ask.english}{item}?"
    if len(question) > ask.at_most or _hides(given, known_as):
        # Own words let a reminder through, and never a message.
        sends = ask.at_most == _MESSAGE_AT_MOST
        if sends and chinese:
            raise CannotShow(
                "（有一個訊息太長或含有無法顯示的字元，不能在一個問題裡完整顯示，"
                "所以沒有傳送。）"
            )
        if sends:
            raise CannotShow(
                f"(I did not {ask.english}: it is too long to show you whole in one "
                "question, or part of it does not show.)"
            )
        if chinese:
            raise CannotShow(
                "（有一項操作太長或含有無法顯示的字元，不能在一個問題裡完整顯示，"
                "所以沒有執行。如果你想做，請用自己的話告訴我。）"
            )
        raise CannotShow(
            f"(I did not {ask.english}: it is too long to show you whole in one "
            "question, or part of it does not show. Ask for it in your own words "
            "if you want it.)"
        )
    return question


@dataclass(frozen=True)
class Waiting:
    """A call that was not carried out, and what the user calls its thing."""

    tool: str
    arguments: str
    known_as: str = ""

    def can_join(self) -> bool:
        """Whether one question may be about this and others."""
        ask, _ = _ask(self.tool, self.arguments)
        return ask is not None and bool(ask.several)

    def words(self) -> str:
        ask, given = _ask(self.tool, self.arguments)
        if ask is None:
            return ""
        return self.known_as if ask.named else _shown(given.get(ask.main, ""))

    def _details(self, now: datetime) -> dict[str, Any]:
        _, given = _ask(self.tool, self.arguments)
        details = {
            key: fold(_shown(value)).lower()
            for key, value in given.items()
            if value not in ("", None)
        }
        if self.tool == "reminder_set" and "when" in details:
            try:
                details["when"] = parse_when(details["when"], now)
            except (ValueError, OverflowError):
                pass
        return details

    def same_as(self, other: "Waiting") -> bool:
        """Whether both would do the same thing.

        A model that is told no may make the call once more, with the time in
        other words. At another time, or on another list, it is another thing.
        """
        now = datetime.now()
        return (
            self.tool == other.tool
            and self.known_as == other.known_as
            and self._details(now) == other._details(now)
        )

    def adds_the_same(self, other: "Waiting") -> bool:
        """Whether both add one thing, though one may say more of it.

        A model that is told no may leave out the list, or some words of the name.
        A reminder and a list entry are compared by their names alone.
        """
        ask, _ = _ask(self.tool, self.arguments)
        if self.tool not in ALSO or other.tool not in ALSO or ask is None:
            return False
        one, two = (fold(call.words()).lower() for call in (self, other))
        if not (_is_within(one, two) or _is_within(two, one)):
            return False
        if self.tool != other.tool:
            return True
        now = datetime.now()
        mine, theirs = self._details(now), other._details(now)
        return all(
            mine[key] == theirs[key] for key in set(mine) & set(theirs) - {ask.main}
        )

    def closeness(self, text: str) -> tuple[float, int]:
        """How much of the name is in the user's *text*, and how much is given."""
        share = _share_from(fold(self.words()).lower(), fold(text).lower())
        return share, len(self._details(datetime.now()))

    def shown_in(self, question: str) -> bool:
        """Whether *question*, from an earlier reply, shows exactly this call."""
        ask, given = _ask(self.tool, self.arguments)
        if ask is None:
            return False
        names = (ask.english, ask.several, ask.chinese, ask.several_chinese)
        return any(name and name in question for name in names) and any(
            _item(ask, given, self.known_as, chinese).lstrip(":： ") in question
            for chinese in (False, True)
        )


def _is_within(name: str, longer: str) -> bool:
    """Whether every word of *name* that tells something is in *longer*."""
    words = [word for word in _tokens(name) if word not in _SMALL_WORDS]
    there = set(_tokens(longer))
    return bool(words) and all(
        word in longer if has_chinese(word) else word in there for word in words
    )


def asked_together(calls: Sequence[Waiting]) -> list[Waiting]:
    """Those of *calls* that one question can be about, beginning with the first.

    Reminders and list entries stay on this PC and can be taken back, so one yes
    may be for several. One with an address is not put among others, where it is
    easily overlooked, and neither is anything that opens, sends or starts. For
    the same reason there are never more than ten.
    """
    first = calls[0]
    if not first.can_join():
        return [first]
    joined = [call for call in calls if call.can_join()]
    plain = [call for call in joined if not _ADDRESS_RE.search(call.arguments.lower())]
    joined = (plain or [first])[:_ASKED_AT_MOST]
    while len(joined) > 1:
        try:
            question_for_all(joined)
            question_for_all(joined, chinese=True)
            break
        except CannotShow:
            joined.pop()
    return joined


def question_for_all(calls: Sequence[Waiting], *, chinese: bool = False) -> str:
    """One question about *calls*, for a yes that carries out all of them.

    It is on one line and shows each call as ``question_for`` does. Raises
    ``CannotShow`` when it gets too long.
    """
    if len(calls) == 1:
        one = calls[0]
        return question_for(
            one.tool, one.arguments, chinese=chinese, known_as=one.known_as
        )
    parts = []
    for tool in dict.fromkeys(call.tool for call in calls):
        same = [call for call in calls if call.tool == tool]
        items = []
        for call in same:
            ask, given = _ask(call.tool, call.arguments)
            assert ask is not None
            items.append(_item(ask, given, call.known_as, chinese).lstrip(":： "))
        if chinese:
            words = ask.several_chinese if len(same) > 1 else ask.chinese
            parts.append(f"{words}：" + "、".join(items))
        else:
            words = ask.several if len(same) > 1 else ask.english
            parts.append(f"{words}: " + ", ".join(items))
    question = (
        "；".join(parts) + "？" if chinese else f"Shall I {'; and '.join(parts)}?"
    )
    if len(question) > _SEVERAL_AT_MOST:
        raise CannotShow(question[:60])
    return question


_NAMED_AT_MOST = 5


def left_out(calls: Sequence[Waiting], *, chinese: bool = False) -> str:
    """A line that names *calls*, which were not carried out or asked about."""
    named = []
    for call in calls[:_NAMED_AT_MOST]:
        ask, _ = _ask(call.tool, call.arguments)
        if ask is None:
            continue
        words = "".join(" " if hides_something(ch) else ch for ch in call.words())
        words = as_it_is(f"{words[:60]}…" if len(words) > 60 else words)
        if chinese:
            named.append(
                ask.chinese.removeprefix("要我").removesuffix("嗎") + f"「{words}」"
            )
        else:
            named.append(f'{ask.english} "{words}"')
    more = len(calls) - _NAMED_AT_MOST
    if chinese:
        rest = f"，另外還有 {more} 項" if more > 0 else ""
        return (
            f"（還沒有做，也不在下面的問題裡：{'；'.join(named)}{rest}。"
            "需要的話請再告訴我。）"
        )
    rest = f"; and {more} more" if more > 0 else ""
    return (
        f"(Not done, and not part of the question below: {'; '.join(named)}{rest}. "
        "Ask me again if you want it.)"
    )


__all__ = [
    "CannotShow",
    "Waiting",
    "asked_together",
    "asks_for",
    "asks_for_nothing",
    "asks_the_same_of",
    "ends_with_a_question_about_a_call",
    "in_own_words",
    "is_a_named_list",
    "is_in_another_language",
    "is_of_another_kind",
    "is_from_the_file",
    "is_plain",
    "last_line",
    "left_out",
    "only_asks_for_it",
    "question_for",
    "question_for_all",
    "says_again",
    "says_again_of_all",
    "says_something_else",
]
