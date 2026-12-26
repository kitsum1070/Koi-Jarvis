"""Telling languages, writing systems and romanised words apart (invented lines)."""

from __future__ import annotations

import pytest

from openjarvis.lyrics.language import language_of

TEXTS = {
    "ja": "夜の窓に小さな船が浮かんでいる\n君の声は遠い町まで届くかな\n",
    "ko": "작은 배가 밤의 창가에 떠 있어\n너의 목소리는 먼 도시까지 닿을까\n",
    "zh": "小船在夜晚的窗边漂着\n你的声音会不会传到远方的城市\n",
    "ru": "Маленькая лодка плывёт у ночного окна\nТвой голос летит до города\n",
    "uk": "Маленький човен пливе біля нічного вікна\nТвій голос лине до її міста\n",
    "th": "เรือลำเล็กลอยอยู่ข้างหน้าต่างยามค่ำคืน\nเสียงของเธอไปถึงเมืองไกล\n",
    "ar": "قارب صغير يطفو قرب نافذة الليل\nصوتك يصل إلى المدينة البعيدة\n",
    "en": "A little boat is floating by the window of the night\n"
    "and your voice will carry all the way to the city\n",
    "es": "Un barco pequeño está en la ventana de la noche\n"
    "y tu voz llega para mí hasta la ciudad que no duerme\n",
    "fr": "Un petit bateau est dans la nuit et je ne dors pas\n"
    "ta voix sur la ville est pour moi la seule que je connais\n",
    "de": "Ein kleines Boot ist in der Nacht und ich bin wach\n"
    "deine Stimme und die Stadt sind nicht weit für mich\n",
    "pt": "Um barco pequeno não dorme e eu não sei o que você me deu\n"
    "a sua voz é uma luz na cidade com o meu amor\n",
}


@pytest.mark.parametrize("code", TEXTS)
def test_language_of_words_as_sung(code):
    found = language_of(TEXTS[code])
    assert (found.code, found.romanised) == (code, False)


ROMANISED = {
    "ja": "yoru no mado ni chiisana fune ga ukande iru\n"
    "kimi no koe wa tooi machi made todoku kana\n",
    "ko": "jageun baega bamui changgae tteo isseo\n"
    "neoui moksorineun meon dosikkaji daheulkka naneun geudae\n",
    "zh": "xiao chuan zai ye wan de chuang bian piao zhe\n"
    "ni de sheng yin hui bu hui dao wo de cheng shi\n",
}


@pytest.mark.parametrize("code", ROMANISED)
def test_romanised_words_are_told_from_the_original(code):
    found = language_of(ROMANISED[code])
    assert (found.code, found.romanised) == (code, True)


def test_a_little_english_does_not_change_the_language():
    mixed = TEXTS["ko"] + "baby come to me tonight, oh my love\n"
    assert language_of(mixed).code == "ko"
    assert language_of(TEXTS["en"] + "君\n").code == "en"


def test_too_little_text_says_nothing():
    assert language_of("").code == ""
    assert language_of("la la la").code == ""
    assert language_of("小船在漂").code == "zh"
