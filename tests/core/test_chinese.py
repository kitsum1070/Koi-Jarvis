"""Tests for finding words inside Chinese text."""

from __future__ import annotations

import pytest

from openjarvis.core import chinese


def test_search_terms_are_pairs_of_characters():
    assert chinese.search_terms("論文大綱") == ["論文", "文大", "大綱"]
    assert chinese.search_terms("茶 and 牛奶, 牛奶") == ["茶", "牛奶"]
    assert chinese.search_terms("only English") == []


def test_without_chinese_keeps_the_other_words():
    assert chinese.without_chinese("COMP5046論文deadline").split() == [
        "COMP5046",
        "deadline",
    ]


def test_rare_cantonese_characters_count():
    assert chinese.has_chinese("\U000282e2")  # the Cantonese word for a lift
    assert not chinese.has_chinese("café, 10 °C")


def test_rank_prefers_the_closer_match():
    rows = [("a", "論文大綱"), ("b", "大綱"), ("c", "牛奶")]
    scores = chinese.rank(chinese.search_terms("論文大綱"), rows)
    assert set(scores) == {"a", "b"}
    assert scores["a"] > scores["b"] > 0


def test_either_script_finds_the_other():
    pytest.importorskip("opencc")
    assert chinese.to_simplified("網易雲音樂") == "网易云音乐"
    assert chinese.other_script("論文 outline") == "论文"
    assert chinese.rank(["論文"], [("a", "论文大纲")])["a"] > 0


def test_other_script_is_empty_without_chinese():
    assert chinese.other_script("outline") == ""
