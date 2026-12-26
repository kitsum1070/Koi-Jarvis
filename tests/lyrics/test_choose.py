"""Weighing results that share a title but not their words (invented lines)."""

from __future__ import annotations

from openjarvis.lyrics.choose import (
    OTHER_RECORDING,
    ROMANISED,
    UNSURE,
    choose,
    other_texts,
)
from openjarvis.lyrics.match import Candidate, SongQuery

JA = (
    "夜の窓に小さな船が浮かんでいる\n君の声は遠い町まで届くかな\n朝が来るまで待っている"
)
ROMAJI = (
    "yoru no mado ni chiisana fune ga ukande iru\n"
    "kimi no koe wa tooi machi made todoku kana\n"
    "asa ga kuru made matte iru"
)
EN = (
    "A little boat is floating by the window of the night\n"
    "and your voice will carry all the way to the city\n"
    "I am waiting for the morning to come"
)
KO = (
    "작은 배가 밤의 창가에 떠 있어\n너의 목소리는 먼 도시까지 닿을까\n"
    "아침이 올 때까지 기다려"
)
OTHER = (
    "Paint the kitchen yellow and leave the radio on\n"
    "we were never any good at keeping plants alive\n"
    "but the kettle knows my name"
)


def timed(words, start=10, step=20):
    lines = words.split("\n")
    return "\n".join(
        f"[{(start + i * step) // 60:02d}:{(start + i * step) % 60:02d}.00]{ln}"
        for i, ln in enumerate(lines)
    )


def cand(pid, words, *, title="紙の月", artist="灯", gap=0.0, provider="lrclib", **kw):
    kw.setdefault("synced", timed(words) if words else None)
    return Candidate(provider, pid, title, artist, "", 200 + gap, **kw)


def song(title="紙の月", artist="灯", duration=200, site=""):
    return SongQuery.from_player(title, artist, duration, site=site)


def ids(choice):
    return [c.provider_id for c in choice.ranked]


def test_the_original_wins_over_romanised_copies_and_translations():
    results = [cand("r1", ROMAJI), cand("en", EN), cand("ja", JA, gap=2)]
    choice = choose(song(), results)
    assert ids(choice)[0] == "ja" and not choice.doubt


def test_only_romanised_words_ask_for_a_second_opinion_then_say_so():
    choice = choose(song(), [cand("r1", ROMAJI)])
    assert choice.doubt == "only romanised words"
    settled = choose(song(), [cand("r1", ROMAJI)], second_opinion=True)
    assert settled.ranked[0].note == ROMANISED


def test_a_translation_alone_is_never_the_answer():
    choice = choose(song(), [cand("en", EN)], second_opinion=True)
    assert choice.ranked == [] and choice.doubt == "words in another language"


def test_the_language_named_in_the_title_decides():
    s = song("Paper Moon -Japanese Ver.-", "The Lanterns")
    both = [
        cand(str(i), KO, title="Paper Moon", artist="The Lanterns") for i in range(3)
    ]
    assert choose(s, both).ranked == []
    mine = cand("ja", JA, title="Paper Moon (Japanese Ver.)", artist="The Lanterns")
    assert ids(choose(s, [*both, mine])) == ["ja"]


def test_words_that_never_mention_the_title_are_checked_once():
    s = song("Kaagaz Ka Chaand", "The Lanterns")
    named = dict(title="Kaagaz Ka Chaand", artist="The Lanterns")
    choice = choose(s, [cand("en", EN, **named)])
    assert choice.doubt == "the title is not in the words"
    assert not choose(s, [cand("en", EN, **named)], second_opinion=True).doubt
    # Three copies of a translation would be very odd.
    copies = [cand(str(i), EN, **named) for i in range(3)]
    assert not choose(s, copies).doubt


def test_licensed_words_settle_a_disagreement():
    s = song("Paper Moon", "The Lanterns")
    named = dict(title="Paper Moon", artist="The Lanterns")
    results = [cand("a", EN, **named), cand("b", OTHER, **named)]
    assert choose(s, results).doubt == "different words under one title"
    results.append(cand("yt", OTHER, provider="ytmusic", **named))
    choice = choose(s, results, second_opinion=True)
    assert not choice.doubt and choice.ranked[0].synced == timed(OTHER)


def test_a_copy_that_starts_at_another_time_is_ranked_down():
    results = [
        cand("late", JA, synced=timed(JA, start=25)),
        cand("a", JA, gap=0.5),
        cand("b", JA, gap=1.0),
        cand("c", JA, gap=1.5),
    ]
    assert ids(choose(song(), results))[0] == "a"


def test_synced_first_then_the_closest_length():
    results = [
        cand("plain", JA, synced=None, plain=JA),
        cand("far", JA, gap=4),
        cand("near", JA, gap=1),
        cand("ends", JA, gap=1, lyricsfile="lines: []"),
    ]
    assert ids(choose(song(), results)) == ["ends", "near", "far", "plain"]


def test_a_live_take_shows_the_words_without_the_timing():
    choice = choose(song("紙の月 (Live)", duration=260), [cand("studio", JA)])
    best = choice.ranked[0]
    assert best.note == OTHER_RECORDING and best.synced is None and best.plain == JA


def test_time_stamps_past_the_end_belong_to_a_longer_cut():
    late = cand("a", JA, synced=timed(JA, start=150, step=40))
    best = choose(song(), [late]).ranked[0]
    assert best.synced is None and best.plain == JA


def test_uploads_that_name_nobody_need_one_performer():
    s = song("紙の月 MV", "some channel", site="youtube")
    results = [cand("a", JA), cand("b", OTHER, artist="別の人")]
    choice = choose(s, results)
    assert choice.ranked == [] and choice.doubt == "performer unknown"


def test_placeholders_and_scraps_are_not_lyrics():
    results = [
        cand("a", "", synced=None, plain="Lyrics not found"),
        cand("b", "", synced=None, plain="[Instrumental]"),
        cand("c", "", synced=None, plain="la"),
    ]
    assert choose(song(), results).ranked == []


def test_instrumental_needs_more_than_one_word_against_many():
    silent = cand("i", "", instrumental=True)
    assert ids(choose(song(), [silent])) == ["i"]
    assert ids(choose(song(), [silent, cand("a", JA), cand("b", JA)]))[0] != "i"


def test_the_same_result_twice_is_kept_once():
    assert ids(choose(song(), [cand("a", JA), cand("a", JA)])) == ["a"]


def test_other_texts_are_offered_once_each_and_marked():
    results = [cand("ja", JA), cand("e1", EN), cand("e2", EN, gap=3), cand("o", OTHER)]
    ranked = choose(song(), results).ranked
    others = other_texts(song(), results, [c for c in ranked if c.provider_id == "ja"])
    assert [c.provider_id for c in others] == ["e1", "o"]
    assert {c.note for c in others} == {UNSURE}
