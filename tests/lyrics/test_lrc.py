"""LRC parsing (plan 7.8)."""

from __future__ import annotations

import pytest

from openjarvis.lyrics.lrc import (
    DEFAULT_LINE_MS,
    LyricsTooLarge,
    parse_lrc,
    parse_lyricsfile,
    plain_text,
)


def texts(parsed):
    return [(ln.start_ms, ln.text) for ln in parsed.lines]


def test_stamp_formats():
    p = parse_lrc("[00:01.50]a\n[00:02.123]b\n[00:03]c\n[00:04:20]d\n[1:00:05.00]e\n")
    assert texts(p) == [
        (1500, "a"),
        (2123, "b"),
        (3000, "c"),
        (4200, "d"),
        (3605000, "e"),
    ]


def test_several_stamps_one_text_and_sorting():
    p = parse_lrc("[00:30.00]chorus\n[00:10.00][00:20.00]repeat\n")
    assert texts(p) == [(10000, "repeat"), (20000, "repeat"), (30000, "chorus")]


def test_same_stamp_twice_is_a_translation():
    p = parse_lrc("[00:10.00]你好\n[00:10.00]Hello\n[00:12.00]next\n")
    assert texts(p) == [(10000, "你好"), (12000, "next")]
    kept = parse_lrc("[00:10.00]你好\n[00:10.00]Hello\n", keep_translation=True)
    assert len(kept.lines) == 2


def test_offset_and_metadata():
    p = parse_lrc(
        "[ar:Someone]\n[ti:Song]\n[offset:+300]\n[length:03:10]\n[00:01.00]x\n"
    )
    assert p.offset_ms == 300
    assert p.meta["ar"] == "Someone" and p.meta["length"] == "03:10"


def test_word_stamps_are_kept_but_not_shown():
    p = parse_lrc("[00:01.00]<00:01.00>Hello <00:01.50>world\n")
    assert p.lines[0].text == "Hello world"
    assert [w.start_ms for w in p.lines[0].words] == [1000, 1500]
    assert p.has_word_timing


def test_gaps_end_the_previous_line_and_are_dropped():
    p = parse_lrc(
        "[00:01.00]one\n[00:04.00]\n[00:10.00]two\n[00:15.00]♪\n[00:20.00]three\n"
    )
    assert texts(p) == [(1000, "one"), (10000, "two"), (20000, "three")]
    assert p.lines[0].end_ms == 4000
    assert p.lines[1].end_ms == 15000
    assert p.lines[2].end_ms == 20000 + DEFAULT_LINE_MS


def test_credits_and_section_tags_are_not_shown():
    lrc = (
        "[00:00.00]作词 : 方文山\n[00:00.50]作曲 : 周杰伦\n"
        "[00:01.00]Composer: Someone\n"
        "[00:05.00][Chorus]\n[00:06.00]real line\n[00:08.00]作词 later is a lyric\n"
    )
    p = parse_lrc(lrc)
    assert [ln.text for ln in p.lines] == ["real line", "作词 later is a lyric"]


def test_lines_past_the_end_are_dropped():
    p = parse_lrc("[00:01.00]a\n[05:00.00]late\n", duration_ms=60_000)
    assert [ln.text for ln in p.lines] == ["a"]


def test_crlf_bom_zero_width_and_control_characters():
    p = parse_lrc("﻿[00:01.00]a​b\x07\r\n[00:02.00]c\r\n")
    assert texts(p) == [(1000, "ab"), (2000, "c")]


def test_markup_stays_text():
    p = parse_lrc("[00:01.00]<b>bold</b> & <script>x</script>\n")
    assert p.lines[0].text == "<b>bold</b> & <script>x</script>"


def test_size_limits():
    with pytest.raises(LyricsTooLarge):
        parse_lrc("x" * (256 * 1024 + 1))
    with pytest.raises(LyricsTooLarge):
        parse_lrc("[00:01.00]a\n" * 3001)


def test_lyricsfile_with_end_times():
    yaml_text = (
        "version: '1.0'\nmetadata:\n  title: T\n  duration_ms: 60000\nlines:\n"
        "- text: first\n  start_ms: 150\n  end_ms: 7130\n"
        "- text: 'second: quoted'\n  start_ms: 7130\n  end_ms: 9000\n"
        "- text: third\n  start_ms: 20000\n  end_ms: 21000\n"
    )
    p = parse_lyricsfile(yaml_text)
    assert p is not None and p.has_end_times
    assert [(ln.start_ms, ln.end_ms, ln.text) for ln in p.lines] == [
        (150, 7130, "first"),
        (7130, 9000, "second: quoted"),
        (20000, 21000, "third"),
    ]


def test_lyricsfile_unknown_shape_is_none():
    assert parse_lyricsfile("lines: nope") is None
    assert parse_lyricsfile("- just a list") is None
    assert parse_lyricsfile("lines:\n- text: a\n  start_ms: soon\n") is None
    assert parse_lyricsfile("") is None


def test_plain_text():
    assert plain_text("[ar:x]\n[00:01.00]one\n[00:02.00]<00:02.00>two\n") == "one\ntwo"


def test_a_heading_before_the_credits_is_not_shown():
    lrc = (
        "[00:00.35]古巨基 - 必杀技\n[00:01.55]作词：林夕\n[00:02.40]作曲：林健华\n"
        "[00:07.27]你近来又再有空\n[00:10.65]我在防备别发功\n"
    )
    texts = [ln.text for ln in parse_lrc(lrc).lines if ln.text]
    assert texts == ["你近来又再有空", "我在防备别发功"]


def test_a_dash_in_the_first_line_is_kept_without_credits():
    lrc = "[00:01.00]Stay - with me\n[00:04.00]tonight\n"
    assert [ln.text for ln in parse_lrc(lrc).lines if ln.text] == [
        "Stay - with me",
        "tonight",
    ]
