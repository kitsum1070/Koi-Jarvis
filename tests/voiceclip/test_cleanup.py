"""Filler removal, the 係 fix and the user dictionary (voiceclip.cleanup)."""

from __future__ import annotations

import os

import pytest

from openjarvis.voiceclip.cleanup import (
    UserDictionary,
    clean_text,
    seed_dictionaries,
    short_language,
    strip_punct,
)


@pytest.mark.parametrize(
    "raw, lang, expected",
    [
        # real SenseVoice output
        (
            "誒我諗住啊啊聽日誒聽日誒去圖書館唔系今日。",
            "yue",
            "我諗住聽日去圖書館唔係今日。",
        ),
        (
            "我而家 skip去第七堆啦誒我諗住啊聽日去圖書館唔系今日。",
            "yue",
            "我而家 skip 去第七堆啦我諗住聽日去圖書館唔係今日。",
        ),
        # sentence-final particles are kept
        ("好啊。", "yue", "好啊。"),
        ("係呀", "yue", "係呀"),
        # a leading 啊 is a filler
        ("啊，你好", "yue", "你好"),
        # a hum on its own disappears
        ("嗯", "yue", ""),
        # a stuttered 唔 is joined to its verb, a real 唔 is kept
        ("唔，係今日", "yue", "唔係今日"),
        ("唔好", "yue", "唔好"),
        # English hesitations
        ("Um, hello there", "en", "Hello there"),
        ("I uh think so", "en", "I think so"),
        ("erm, ok", "en", "Ok"),
        ("hmm", "en", ""),
    ],
)
def test_fillers(raw, lang, expected):
    assert clean_text(raw, lang) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("呢個系統系咁", "呢個系統係咁"),  # 系統 stays, the verb becomes 係
        ("我哋要聯繫佢", "我哋要聯繫佢"),  # 聯繫 stays
        ("佢都繫", "佢都係"),  # OpenCC's 都繫 is really 都係
    ],
)
def test_hai_fix_in_cantonese(raw, expected):
    assert clean_text(raw, "yue") == expected


def test_hai_fix_not_for_mandarin_or_japanese():
    assert clean_text("呢個系", "zh") == "呢個系"
    assert clean_text("体系", "ja") == "体系"


def test_hai_fix_for_cantonese_spoken_with_en_key():
    assert clean_text("又唔系話超大聲嗰種。", "en") == "又唔係話超大聲嗰種。"


def test_space_between_chinese_and_english():
    assert clean_text("聽日send份notes嚟", "yue") == "聽日 send 份 notes 嚟"


def _dictionary(tmp_path, replacements="", vocab=""):
    r, v = tmp_path / "replacements.txt", tmp_path / "vocab.txt"
    if replacements:
        r.write_text(replacements, encoding="utf-8")
    if vocab:
        v.write_text(vocab, encoding="utf-8")
    return UserDictionary(r, v)


def test_replacements_file(tmp_path):
    d = _dictionary(
        tmp_path,
        replacements="# comment\nbristle station => Bristol station\n批房 => Python\n"
        "not a rule\n",
    )
    assert (
        clean_text("I am at Bristle Station now", "en", d) == "I am at Bristol station now"
    )
    assert clean_text("你嗰本批房書", "yue", d) == "你嗰本 Python 書"


def test_replacements_reload_when_file_changes(tmp_path):
    d = _dictionary(tmp_path, replacements="foo => bar\n")
    path = tmp_path / "replacements.txt"
    assert clean_text("foo", "en", d) == "Bar"
    path.write_text("foo => baz\n", encoding="utf-8")
    st = os.stat(path)
    os.utime(path, (st.st_atime, st.st_mtime + 5))  # make sure the mtime differs
    assert clean_text("foo", "en", d) == "Baz"


def test_missing_dictionary_files_are_fine(tmp_path):
    d = UserDictionary(tmp_path / "nope.txt", tmp_path / "nope2.txt")
    assert clean_text("hello", "en", d) == "Hello"
    assert clean_text("hello", "en") == "Hello"


VOCAB = (
    "# comment\nreinforcement learning\nintractable\nundecidable\nterminate\nnotes\n"
)


@pytest.mark.parametrize(
    "raw, expected",
    [
        (
            "聽日幫我 send 翻 look sir 我要 one 下 reinforce learning 先考試。",
            "聽日幫我 send 翻 look sir 我要 one 下 reinforcement learning 先考試。",
        ),
        (
            "我要温下 reinforceman learning 先考試。",
            "我要温下 reinforcement learning 先考試。",
        ),
        (
            "我要溫下rainforcement learning先考試",
            "我要溫下 reinforcement learning 先考試",
        ),
        ("It is intractible.", "It is intractable."),
    ],
)
def test_vocab_fixes_near_misses(tmp_path, raw, expected):
    assert clean_text(raw, "yue", _dictionary(tmp_path, vocab=VOCAB)) == expected


@pytest.mark.parametrize(
    "text",
    [
        "The nodes are connected.",  # short terms (notes) are never fuzzy matched
        "It terminated early.",  # inflections stay
        "Meet me at this station.",  # too far from any term
        "Can you send me the lecture for tomorrow?",
        "Reinforcement learning is fun.",  # already right
        "I like learning.",
    ],
)
def test_vocab_leaves_other_words(tmp_path, text):
    assert clean_text(text, "en", _dictionary(tmp_path, vocab=VOCAB)) == text


def test_no_vocab_file_changes_nothing():
    assert clean_text("reinforce learning", "en") == "Reinforce learning"


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("testing  testing .", "Testing testing."),
        ("well done is better than well said .", "Well done is better than well said."),
        ("Hello , world !", "Hello, world!"),
        ("我要温下 reinforce learning 先考試 .", "我要温下 reinforce learning 先考試."),
        ("Use .NET and node .js", "Use .NET and node .js"),  # a leading dot stays
    ],
)
def test_no_space_before_english_punctuation(raw, expected):
    assert clean_text(raw, "en") == expected


@pytest.mark.parametrize(
    "raw, lang, expected",
    [
        (
            "誒我諗住啊啊聽日誒聽日誒去圖書館唔系今日。",
            "yue",
            "我諗住聽日去圖書館唔係今日。",
        ),
        (
            "誒誒好啦，誒我咁我咁誒我諗住聽日先去圖書館誒好啦。",
            "yue",
            "好啦，我咁我諗住聽日先去圖書館好啦。",
        ),
        (
            "Well, can you send me Can you send me the lecture notes.",
            "en",
            "Well, can you send me the lecture notes.",
        ),
        ("Limit by data. Limit by data.", "en", "Limit by data."),
    ],
)
def test_repeated_phrases_are_collapsed(raw, lang, expected):
    assert clean_text(raw, lang) == expected


@pytest.mark.parametrize(
    "text",
    [
        "慢慢行，啱啱到，試試佢。",  # single character doubling is normal Cantonese
        "我哋行下行下就到。",  # verb + 下 reduplication is meant
        "開開心心咁返工。",
        "Very very good.",  # one repeated English word is kept
        "No no, that is fine.",
    ],
)
def test_normal_repetition_is_kept(text):
    assert clean_text(text, "yue") == text


LECTURE = "handcrafted\ninference\nexplicit\n"


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("NLP is handcraft model.", "NLP is handcrafted model."),
        ("It is about infference.", "It is about inference."),
        ("An explisit model.", "An explicit model."),
    ],
)
def test_lecture_terms(tmp_path, raw, expected):
    assert clean_text(raw, "en", _dictionary(tmp_path, vocab=LECTURE)) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Reduce the interference.",
        "Many inferences.",
        "Explicitly stated.",
        "An implicit model.",
    ],
)
def test_lecture_terms_leave_similar_words(tmp_path, text):
    assert clean_text(text, "en", _dictionary(tmp_path, vocab=LECTURE)) == text


@pytest.mark.parametrize(
    "text, expected",
    [
        ("我諗住聽日去圖書館。", "我諗住聽日去圖書館"),
        ("好啦，我諗住聽日先去圖書館好啦。", "好啦我諗住聽日先去圖書館好啦"),
        (
            "Well, can you send me the lecture notes?",
            "Well can you send me the lecture notes",
        ),
        ("Hello, world!!", "Hello world"),
        ("聽日 send 份 notes，然後 email 我。", "聽日 send 份 notes 然後 email 我"),
        ("我要 send email，然後返屋企", "我要 send email 然後返屋企"),
        (
            "Use .NET 3.5 and node .js, don't e-mail.",
            "Use .NET 3.5 and node .js don't e-mail",
        ),
        ("", ""),
    ],
)
def test_strip_punct(text, expected):
    assert strip_punct(text) == expected


@pytest.mark.parametrize(
    "code, expected",
    [
        ("yue-Hant-HK", "yue"),
        ("zh-HK", "yue"),
        ("cmn-Hans-CN", "zh"),
        ("zh-TW", "zh"),
        ("en-GB", "en"),
        ("ja-JP", ""),
        ("", ""),
    ],
)
def test_short_language(code, expected):
    assert short_language(code) == expected


def test_seed_dictionaries_never_overwrites(tmp_path):
    r, v = tmp_path / "replacements.txt", tmp_path / "vocab.txt"
    v.write_text("mine\n", encoding="utf-8")
    seed_dictionaries(r, v)
    assert r.read_text(encoding="utf-8").startswith("# Words the model")
    assert v.read_text(encoding="utf-8") == "mine\n"
    # the template itself changes nothing
    assert clean_text("list station", "en", UserDictionary(r, v)) == "List station"
