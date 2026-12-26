"""Chinese times are read by the reminder code itself, or refused."""

from __future__ import annotations

from datetime import datetime

import pytest

from openjarvis.reminders.chinese_times import in_english, mentions_time
from openjarvis.reminders.repeats import (
    RepeatTimeError,
    parse_repeat,
    split_repeat_request,
)
from openjarvis.reminders.timeparse import (
    DateError,
    TimeParseError,
    TimePassedError,
    VagueTimeError,
    find_repeat,
    parse_day,
    parse_snooze,
    parse_when,
    split_reminder_request,
)

NOW = datetime(2026, 12, 23, 14, 5)  # a Wednesday


def _at(day: int, hour: int, minute: int = 0) -> datetime:
    """That day of December 2026, or of January from 32."""
    if day > 31:
        return datetime(2027, 1, day - 31, hour, minute)
    return datetime(2026, 12, day, hour, minute)


@pytest.mark.parametrize(
    "phrase, due",
    [
        # The next one to come, as in English.
        ("八點半", _at(23, 20, 30)),
        ("八点半", _at(23, 20, 30)),
        ("8點半", _at(23, 20, 30)),
        ("兩點", _at(24, 14)),
        ("三點鐘", _at(23, 15)),
        ("八時三十分", _at(23, 20, 30)),
        ("八點零五", _at(23, 20, 5)),
        ("8點05分", _at(23, 20, 5)),
        ("二十點十五分", _at(23, 20, 15)),
        # The long hand on the 3, and fives of minutes.
        ("三點三", _at(23, 15, 15)),
        ("三點四個字", _at(23, 15, 20)),
        ("八點一刻", _at(23, 20, 15)),
        ("八點三刻", _at(23, 20, 45)),
        # A day, a part of the day, or both.
        ("今晚八點", _at(23, 20)),
        ("今晚 8:30", _at(23, 20, 30)),
        ("今天 19:00", _at(23, 19)),
        ("聽朝七點一刻", _at(24, 7, 15)),
        ("明天早上九点", _at(24, 9)),
        ("聽日三點", _at(24, 15)),
        ("下晝三點", _at(23, 15)),
        ("下午兩點", _at(24, 14)),
        ("中午十二點半", _at(24, 12, 30)),
        ("後日", _at(25, 9)),
        ("後日朝早十點", _at(25, 10)),
        ("后天晚上八点", _at(25, 20)),
        ("大後日下晝四點", _at(26, 16)),
        ("星期五三點", _at(25, 15)),
        ("禮拜五晚八點", _at(25, 20)),
        ("今個星期六", _at(26, 9)),
        ("下星期三", _at(30, 9)),
        # Not the coming Friday, which "next friday" is in English.
        ("下星期五", _at(32, 9)),
        ("下个礼拜一早上九点", _at(28, 9)),
        ("12月24號下晝六點", _at(24, 18)),
        ("十二月廿五日星期五", _at(25, 9)),
        ("一月二日", _at(33, 9)),
        ("廿六號朝早", _at(26, 9)),
        # After midnight.
        ("今晚十二點", _at(24, 0)),
        ("聽晚一點", _at(25, 1)),
        ("聽日凌晨兩點", _at(24, 2)),
        # From now.
        ("二十分鐘後", _at(23, 14, 25)),
        ("过二十分钟", _at(23, 14, 25)),
        ("半個鐘後", _at(23, 14, 35)),
        ("一個半小時後", _at(23, 15, 35)),
        ("個半鐘後", _at(23, 15, 35)),
        ("一小時二十分鐘後", _at(23, 15, 25)),
        ("三個字後", _at(23, 14, 20)),
        ("120分鐘後", _at(23, 16, 5)),
        ("三日後下晝三點", _at(26, 15)),
        ("兩個星期後", _at(37, 14, 5)),
        # With English around it.
        ("at 八點半", _at(23, 20, 30)),
        ("by 星期五", _at(25, 9)),
    ],
)
def test_a_time_in_chinese_is_read(phrase: str, due: datetime) -> None:
    assert parse_when(phrase, NOW) == due


@pytest.mark.parametrize(
    "phrase",
    [
        # One or the other.
        "五六點",
        "八點或九點",
        "八點到九點",
        "八點十",  # ten past in Mandarin, ten to nine in Cantonese
        "八點十一",
        # No time on the clock.
        "陣間",
        "遲啲",
        "朝早",
        "下晝",
        "三日",
        "十分",
        "一個月後",
        # They contradict themselves, or do not exist.
        "朝早十二點",
        "下晝十點",
        "朝早20:00",
        "廿五點",
        "八點七十分",
        # Over, or something else altogether.
        "上星期五",
        "尋日",
        "幾點",
        "八點食飯",
        "食飯",
    ],
)
def test_what_is_not_clear_is_refused(phrase: str) -> None:
    assert in_english(phrase) is None
    with pytest.raises(TimeParseError):
        parse_when(phrase, NOW)


def test_the_reason_is_the_one_that_english_gets() -> None:
    with pytest.raises(VagueTimeError):
        parse_when("八點前", NOW)
    with pytest.raises(TimePassedError):
        parse_when("今朝九點", NOW)
    with pytest.raises(TimePassedError):
        parse_when("今個星期一", NOW)
    with pytest.raises(DateError):
        parse_when("二月三十日", NOW)
    with pytest.raises(DateError):
        parse_when("12月25日星期四", NOW)  # it is a Friday
    with pytest.raises(RepeatTimeError):
        parse_repeat("逢星期一")


@pytest.mark.parametrize(
    "phrase, meaning",
    [
        ("逢星期一朝早九點", "every Monday at 09:00"),
        ("每個禮拜二四晚上七點", "every Tuesday and Thursday at 19:00"),
        ("每周一和周四晚上七点", "every Monday and Thursday at 19:00"),
        ("逢星期六同埋星期日十點", "every Saturday and Sunday at 10:00"),
        ("星期一至五早上八點", "every weekday at 08:00"),
        ("平日朝早八點", "every weekday at 08:00"),
        ("每日夜晚十點", "every day at 22:00"),
        ("每晚十一點半", "every day at 23:30"),
        ("每晚十二點", "every day at 00:00"),
        ("每天早上7:30", "every day at 07:30"),
        ("每朝", "every day at 09:00"),
    ],
)
def test_a_repeat_in_chinese_is_read(phrase: str, meaning: str) -> None:
    assert find_repeat(phrase, any_word=True)
    assert parse_repeat(phrase).describe() == meaning


@pytest.mark.parametrize("phrase", ["每個月一號", "每兩日", "隔日", "每個鐘"])
def test_a_repeat_that_cannot_be_set_is_refused(phrase: str) -> None:
    assert not find_repeat(phrase, any_word=True)
    with pytest.raises(TimeParseError):
        parse_when(phrase, NOW)


def test_friday_next_week_is_read_in_english_too() -> None:
    assert parse_when("friday next week at 9am", NOW) == _at(32, 9)
    assert parse_when("next friday", NOW) == _at(25, 9)


def test_due_dates_and_snoozes_read_the_same_words() -> None:
    assert parse_day("下星期五", NOW)[0] == _at(32, 0).date()
    assert parse_day("by 後日", NOW)[0] == _at(25, 0).date()
    assert parse_snooze("十分鐘", NOW) == _at(23, 14, 15)
    assert parse_snooze("until 八點", NOW) == _at(23, 20)


@pytest.mark.parametrize(
    "text",
    [
        "remind me to 熄爐 at 八點半",
        "remind me 聽朝八點 to 交功課",
        "remind me to 聽日交功課 at 8pm",
        "remind me to 每日食藥 at 9am",
        # The last words alone are another time.
        "remind me to call mum at 3pm 聽日",
        "remind me to call mum 三點 星期五",
        "remind me to call mum in 1 hour 30分鐘",
        "remind me to call mum 下個月 25號",
        "remind me to call mum 差五分 三點",
        "remind me to call mum 開會前 十分鐘",
        "remind me to 倒垃圾 at 9pm 逢星期三",
        "remind me every wednesday to 倒垃圾 at 三點",
    ],
)
def test_a_request_with_a_chinese_time_is_left_to_the_model(text: str) -> None:
    assert split_reminder_request(text, NOW) is None
    assert split_repeat_request(text) is None


def test_other_words_in_chinese_are_answered_as_before() -> None:
    task, due, _ = split_reminder_request("remind me to 買多一點奶 at 5pm", NOW)
    assert (task, due) == ("買多一點奶", _at(23, 17))


@pytest.mark.parametrize(
    "phrase",
    ["2,3個鐘後", "5,10分鐘後", "2,3點", "2，3點", "2 3點", "今晚1,2點", "2,3日後"]
    + ["1,2號", "二 十點", "十, 二十分鐘後", "廿 三號", "1月110點"],
)
def test_two_numbers_are_not_read_as_one(phrase: str) -> None:
    assert in_english(phrase) is None
    with pytest.raises(TimeParseError):
        parse_when(phrase, NOW)


@pytest.mark.parametrize(
    "phrase, due",
    [
        ("1月2 10點", _at(33, 10)),
        ("1月2，朝早10點", _at(33, 10)),
        ("1月3 12:30", _at(34, 12, 30)),
        ("1月一 十一點", _at(32, 11)),
        ("1月2三點", _at(33, 15)),
        ("星期五, 十點", _at(25, 10)),
        ("12月24號 3點", _at(24, 15)),
        ("1月 2號 10 點", _at(33, 10)),
        ("一個鐘頭後", _at(23, 15, 5)),
        ("聽日黃昏六點", _at(24, 18)),
    ],
)
def test_numbers_with_a_word_between_them_stay_apart(phrase, due) -> None:
    assert parse_when(phrase, NOW) == due


@pytest.mark.parametrize(
    "text, there",
    [
        ("聽日交功課", True),
        ("八點食飯", True),
        ("半個鐘後熄爐", True),
        ("買早餐", False),
        ("一點都唔好食", False),
        ("買多一點奶", False),
        ("三個人", False),
        ("tomorrow", False),
    ],
)
def test_a_note_that_speaks_of_a_time_is_known(text: str, there: bool) -> None:
    assert mentions_time(text) is there
