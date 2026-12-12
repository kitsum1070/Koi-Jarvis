"""Tests for keeping Chinese translations in the asked-for script and wording."""

from __future__ import annotations

import pytest

from openjarvis.server import chinese_script as cs

opencc = pytest.importorskip("opencc")


def test_simplified_sentence_inside_traditional_is_converted():
    mixed = "我无法直接访问实时天气数据。您想讓我查看更詳細的天氣預報嗎？"
    out = cs.finish(mixed, "zh-HK")
    assert out == "我無法直接訪問實時天氣數據。您想讓我查看更詳細的天氣預報嗎？"


def test_traditional_text_is_left_alone():
    # A blind Simplified-to-Traditional pass would turn 干擾 into 幹擾.
    assert cs.finish("請不要干擾他。", "zh-TW") == "請不要干擾他。"


def test_hong_kong_words_replace_taiwan_words():
    assert (
        cs.finish("請到網路上下載軟體，裡面有說明。", "zh-HK")
        == "請到網絡上下載軟件，裏面有說明。"
    )
    assert cs.finish("軟體動物", "zh-HK") == "軟體動物"
    assert cs.finish("請到網路上下載軟體。", "zh-TW") == "請到網路上下載軟體。"


def test_simplified_target_gets_simplified():
    assert cs.finish("天氣數據", "zh-CN") == "天气数据"


def test_other_languages_and_codes():
    assert cs.finish("hello", "ja") == "hello"
    assert cs.google_target("zh-HK") == "zh-TW"
    assert cs.google_target("yue") == "yue"
    assert cs.is_chinese("yue") and cs.is_chinese("zh-HK") and not cs.is_chinese("ja")
