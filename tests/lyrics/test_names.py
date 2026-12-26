"""Every name a title or an artist can be read as."""

from __future__ import annotations

import pytest

from openjarvis.lyrics.names import (
    fold_title,
    named_in,
    names_meet,
    read_artist,
    read_title,
    split_scripts,
)


@pytest.mark.parametrize(
    "title, name",
    [
        ("Paper Moon - Remastered 2011", "Paper Moon"),
        ("Paper Moon (feat. Somebody)", "Paper Moon"),
        ("ピースサイン - Peace Sign", "ピースサイン"),
        ("ピースサイン - Peace Sign", "Peace Sign"),
        ("Through the Night(밤편지)", "밤편지"),
        ("Paper Moon - From 'The Film'", "Paper Moon"),
        ("Paper Moon (Ed Sheeran)", "Paper Moon (Ed Sheeran)"),
    ],
)
def test_titles_from_a_music_app(title, name):
    assert fold_title(name) in read_title(title).full


@pytest.mark.parametrize(
    "title, name",
    [
        ("The Lanterns - Paper Moon (Official Video)", "Paper Moon"),
        ("【MV full】 恋の船 / The Lanterns[公式] - Koi no Fune", "恋の船"),
        ("燈籠樂隊 The Lanterns-紙月亮 官方MV", "紙月亮"),
        ("燈籠樂隊《紙月亮》電影《夜船》主題曲 MV", "紙月亮"),
        ("Los Faroles - Luna de Papel (En Vivo)", "Luna de Papel"),
        ("مصابيح - قمر من ورق (حصرياً) | 2020", "قمر من ورق"),
    ],
)
def test_titles_of_uploads(title, name):
    assert fold_title(name) in read_title(title, video=True).full


def test_versions_and_languages():
    assert read_title("Paper Moon (Acoustic Live)").variants == {"live", "acoustic"}
    assert read_title("Paper Moon -Japanese Ver.-").language == "ja"
    assert read_title("Paper Moon (Eng Sub)").language == ""
    assert read_title("Paper Moon (En Vivo)").variants == {"live"}
    assert read_title("Paper Moon (Piano Version)").played
    # Words that only contain a version's name.
    assert not read_title("Alive").variants
    assert not read_title("Mr. Lantern").variants
    assert read_title("Whenever, Wherever").names == ("Whenever, Wherever",)


def test_part_numbers_are_spelt_one_way():
    assert fold_title("Moon, Pt. II") == fold_title("Moon Part 2")
    assert fold_title("Moon, Pt. 1") != fold_title("Moon, Pt. 2")


def test_split_scripts():
    assert split_scripts("紙月亮 Paper Moon") == ("紙月亮", "Paper Moon")
    assert split_scripts("Paper Moon") == ("", "")
    assert split_scripts("我 love 你") == ("", "")


@pytest.mark.parametrize(
    "a, b, same",
    [
        ("燈籠樂隊 The Lanterns", "The Lanterns", True),
        ("The Lanterns & Somebody", "Lanterns", True),
        ("Chan, Eason", "Eason Chan", True),
        ("BTS (방탄소년단)", "방탄소년단", True),
        ("V", "BoyWithUke V", False),
        ("The Lanterns", "The Candles", False),
    ],
)
def test_performers(a, b, same):
    assert names_meet(read_artist(a), read_artist(b)) is same


def test_a_performer_named_in_a_title_or_channel():
    assert named_in(read_artist("The Lanterns"), "Paper Moon | TheLanternsVEVO")
    assert not named_in(read_artist("Ann"), "Planning my week")
