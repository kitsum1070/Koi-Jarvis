"""Tests for short messages and replies in Chinese."""

from __future__ import annotations

import pytest

from openjarvis.agents import chinese_phrases as zh
from openjarvis.agents.orchestrator import claims_unbacked_action
from openjarvis.agents.quick_commands import (
    QuickCommand,
    match_acknowledgement,
    match_quick_command,
)


@pytest.mark.parametrize(
    "text, action",
    [
        ("暫停", "pause"),
        ("暫停音樂", "pause"),
        ("Jarvis，唔該幫我暫停首歌", "pause"),
        ("停咗首歌佢啦", None),
        ("停止播放", "pause"),
        ("停歌", "pause"),
        ("请暂停一下", "pause"),
        ("繼續播放", "play"),
        ("继续播歌", "play"),
        ("下一首", "next"),
        ("下一首歌唔該", "next"),
        ("播下一首", "next"),
        ("轉歌", "next"),
        ("跳過這首歌", "next"),
        ("換首歌啦", "next"),
        ("上一首", "previous"),
        ("呢首歌叫咩名呀？", "status"),
        ("這首歌是誰唱的", "status"),
        ("而家播緊咩歌", "status"),
        ("靜音", "mute"),
        ("取消靜音", "unmute"),
        ("大聲啲", "volume_up"),
        ("大声一点", "volume_up"),
        ("調高音量", "volume_up"),
        ("細聲啲啦", "volume_down"),
        ("小聲一點", "volume_down"),
        ("音量調低", "volume_down"),
        # Too short or too long to be sure.
        ("停", None),
        ("繼續", None),
        ("繼續講", None),
        ("幫我暫停訂閱呢個服務", None),
        ("下一首我想聽陳奕迅", None),
        ("暫停係咩意思", None),
        ("大聲啲讀出嚟", None),
    ],
)
def test_media_commands(text, action):
    expected = QuickCommand("media_control", {"action": action}) if action else None
    assert match_quick_command(text) == expected


def test_other_commands():
    assert match_quick_command("音量調到30%") == QuickCommand(
        "media_control", {"action": "set_volume", "level": 30}
    )
    assert match_quick_command("音量 300") is None
    assert match_quick_command("隱藏歌詞") == QuickCommand("lyrics", {"action": "hide"})
    assert match_quick_command("顯示歌詞") == QuickCommand("lyrics", {"action": "show"})
    assert match_quick_command("睇下我嘅提醒") == QuickCommand("reminder_list")
    assert match_quick_command("提醒我五點煮飯") is None


def test_opens_only_exact_names(monkeypatch):
    names = {"spotify", "微信", "youtube"}
    monkeypatch.setattr(
        "openjarvis.agents.quick_commands._names_something_exactly",
        lambda target: target.lower() in names,
    )
    assert match_quick_command("打開微信") == QuickCommand(
        "open_on_pc", {"target": "微信"}
    )
    assert match_quick_command("幫我開Spotify").arguments == {"target": "spotify"}
    assert match_quick_command("開 YouTube 唔該").arguments == {"target": "youtube"}
    assert match_quick_command("開會筆記") is None


def test_english_commands_with_chinese_words_still_work():
    command = match_quick_command("remind me to 買餸 at 5pm")
    assert command.tool == "reminder_set" and command.arguments["text"] == "買餸"


@pytest.mark.parametrize(
    "text, last_reply, answer",
    [
        ("多謝晒！", "", "唔使客氣。"),
        ("謝謝你", "", "不客氣。"),
        ("谢谢", "", "不客气。"),
        ("好呀", "已經加入清單。", "OK。"),
        ("收到", "", "OK。"),
        ("好呀", "要唔要我幫你設定提醒", None),
        ("好的", "要我帮你打开吗？", None),
        ("好", "Shall I add it?", None),
        ("好味", "", None),
        ("多謝你幫我寫封信", "", None),
    ],
)
def test_acknowledgements(text, last_reply, answer):
    assert match_acknowledgement(text, last_reply) == answer


@pytest.mark.parametrize(
    "reply",
    [
        "我已經幫你設定咗五點嘅提醒。",
        "好的，已加入購物清單。",
        "已經幫你打開Spotify喇！",
        "我而家幫你搜尋最新消息。",
        "我會幫你暫停音樂。",
        "我正在為你播放陳奕迅的歌。",
        "正在播放《富士山下》。",
        "好，我帮你打开了记事本。",
        "我刚刚保存了这个笔记。",
    ],
)
def test_claims_in_chinese_are_noticed(reply):
    assert claims_unbacked_action(reply)


@pytest.mark.parametrize(
    "reply",
    [
        "你好！有什麼可以幫你？",
        "要我幫你設定提醒嗎？",
        "想我幫你打開佢嗎？",
        "我可以幫你設定提醒、播放音樂同埋搜尋資料。",
        "香港嘅地鐵喺1979年開始營運。",
        "故宮現在開放參觀，門票要預先訂。",
        "你可以喺設定入面打開藍牙。",
        "論文大綱應該包括引言、方法同埋結論。",
    ],
)
def test_ordinary_chinese_replies_are_not_claims(reply):
    assert not claims_unbacked_action(reply)


def test_a_question_does_not_ask_for_an_action():
    assert zh.only_asks("份功課幾時交？", "keep")
    assert zh.only_asks("呢張相係邊度", "search")
    assert not zh.only_asks("幫我加入行事曆好嗎", "keep")
    assert not zh.only_asks("上網查下呢間餐廳好唔好食？", "search")
    assert not zh.only_asks("提醒我聽日交功課", "keep")
