"""Due dates: reading them from text, commands, views and the tools."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from openjarvis.quick_lists.due import DueError, due_label, read_due, split_due
from openjarvis.quick_lists.entries import Kind
from openjarvis.quick_lists.service import QuickLists
from openjarvis.tools.quick_lists import build_quick_list_tools

# A Tuesday evening.
NOW = datetime(2026, 12, 22, 19, 0)
FRIDAY = date(2026, 12, 25)


@pytest.fixture
def lists(lists: QuickLists, clock) -> QuickLists:
    clock.current = NOW.replace(tzinfo=timezone.utc)
    return lists


@pytest.fixture
def tools(lists: QuickLists) -> dict:
    return {t.spec.name: t for t in build_quick_list_tools(lists)}


@pytest.mark.parametrize(
    ("text", "title", "day"),
    [
        ("hand in the essay by 14 January", "hand in the essay", date(2027, 1, 14)),
        ("Pay rent due 1 Jan", "Pay rent", date(2027, 1, 1)),
        ("NLP essay is due friday", "NLP essay", FRIDAY),
        ("homework that's due Friday", "homework", FRIDAY),
        ("essay (due 14/1)", "essay", date(2027, 1, 14)),
        ("essay, due: tomorrow", "essay", date(2026, 12, 23)),
        ("email Bob by 24/12.", "email Bob", date(2026, 12, 24)),
        ("report due by fri", "report", FRIDAY),
        ("report due in 3 days", "report", FRIDAY),
        ("report due today", "report", NOW.date()),
        ("report by 14 January 2030", "report", date(2030, 1, 14)),
        ("report by 2027-01-14", "report", date(2027, 1, 14)),
        ("book a table for the 24th by friday", "book a table for the 24th", FRIDAY),
        ("form by Friday at 5pm", "form", FRIDAY),
    ],
)
def test_a_deadline_at_the_end_is_the_due_date(text: str, title: str, day) -> None:
    read = split_due(text, NOW)
    assert (read.title, read.due.day) == (title, day)


@pytest.mark.parametrize(
    "text",
    [
        "book a table for 24 December",
        "meet Ana on Friday",
        "cook dinner at 1630",
        "send the form by 5pm",
        "stop by tomorrow",
        "ask when the rent is due friday",
        "check what was due friday",
        "water the plants every day by friday",
        "scale the recipe by 3/4",
        "listen to 1989 by Taylor Swift",
        "report by the end of January",
        "report by monday or tuesday",
        "photo by May",
        "buy 2 by 4 timber",
        "by friday",
        "report due in 20 minutes",
        "report by 14 january 27",
    ],
)
def test_any_other_text_stays_as_it_is(text: str) -> None:
    read = split_due(text, NOW)
    assert (read.title, read.due, read.problem) == (text, None, "")


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("report by 31 February", "does not exist"),
        ("report by Friday 1 February", "is a Monday, not a Friday"),
        ("report by 14 January 2025", "already passed"),
    ],
)
def test_an_impossible_deadline_is_explained(text: str, problem: str) -> None:
    read = split_due(text, NOW)
    assert (read.title, read.due) == (text, None)
    assert problem in read.problem


def test_today_counts_after_nine_and_on_its_own_weekday() -> None:
    assert read_due("today", NOW).day == NOW.date()
    assert read_due("tuesday", NOW).day == NOW.date()
    assert read_due("next tuesday", NOW).day == date(2026, 12, 29)
    assert read_due("due friday", NOW).day == FRIDAY
    assert read_due("a week", NOW).day == date(2026, 12, 29)


@pytest.mark.parametrize("words", ["5pm", "in 2 hours", "end of term", "2025-01-14"])
def test_words_without_a_coming_day_are_refused(words: str) -> None:
    with pytest.raises(DueError):
        read_due(words, NOW)


def test_labels() -> None:
    today = NOW.date()
    assert due_label(today, today) == "due today"
    assert due_label(date(2026, 12, 23), today) == "due tomorrow"
    assert due_label(date(2027, 1, 14), today) == "due Thu 14 Jan 2027"
    assert due_label(date(2026, 12, 18), today) == "overdue, was due Fri 18 Dec"


class TestCommands:
    def test_add_says_the_date_back(self, lists: QuickLists) -> None:
        assert lists.handle_command("/add", "hand in the essay by 14 January") == (
            "Added #1 hand in the essay (tasks), due Thu 14 Jan 2027"
        )
        assert lists.handle_command("/add", "shopping: milk by tomorrow") == (
            "Added #2 milk (shopping), due tomorrow (Wed 23 Dec)"
        )

    def test_a_date_given_later_is_set_on_the_entry_there(self, lists) -> None:
        lists.handle_command("/add", "essay")
        assert lists.handle_command("/add", "Essay by friday") == (
            "Already on the list, so not added again: #1 essay (tasks), "
            "due Fri 25 Dec. Its due date was set."
        )
        moved = lists.handle_command("/add", "essay by 14 January")
        assert moved.endswith("Its due date was changed from Fri 25 Dec.")
        assert lists.handle_command("/add", "essay").endswith("due Thu 14 Jan 2027")
        assert len(lists.repository.list_entries()) == 1

    def test_a_time_of_day_stays_in_the_title(self, lists: QuickLists) -> None:
        assert lists.handle_command("/add", "send the form by friday at 5pm") == (
            "Added #1 send the form by 5pm (tasks), due Fri 25 Dec"
        )

    def test_an_impossible_date_is_kept_as_text(self, lists: QuickLists) -> None:
        assert lists.handle_command("/add", "report by 31 February") == (
            "Added #1 report by 31 February (tasks). "
            "No due date was set. That date does not exist."
        )

    def test_due_sets_changes_and_removes(self, lists: QuickLists) -> None:
        lists.add("essay")
        assert lists.handle_command("/due", "1 friday") == (
            "Due Fri 25 Dec: #1 essay (tasks)"
        )
        assert lists.handle_command("/due", "#1 14 January").startswith(
            "Due Thu 14 Jan"
        )
        assert "already passed" in lists.handle_command("/due", "1 14 January 2025")
        assert lists.repository.get(1).due_on == date(2027, 1, 14)
        assert "time (by 5pm) was left out" in lists.handle_command(
            "/due", "1 friday 5pm"
        )
        assert lists.handle_command("/due", "1 none") == "No due date: #1 essay (tasks)"
        assert lists.repository.get(1).due_on is None

    def test_due_mistakes_are_replies(self, lists: QuickLists) -> None:
        assert "Usage" in lists.handle_command("/due", "1")
        assert "not an entry number" in lists.handle_command("/due", "friday 1")
        assert lists.handle_command("/due", "9 friday") == "No entry with number 9."

    def test_done_hides_the_date_and_reopen_shows_it(self, lists: QuickLists) -> None:
        lists.add("essay", due_on=FRIDAY)
        assert lists.handle_command("/done", "1") == "Done: #1 essay"
        assert "due" not in lists.render_recently_done()
        assert lists.handle_command("/reopen", "1") == (
            "Reopened #1 essay (tasks), due Fri 25 Dec"
        )


class TestViews:
    def test_soonest_first_then_the_rest_in_the_old_order(
        self, lists: QuickLists
    ) -> None:
        lists.add("first")
        lists.add("later", due_on=date(2027, 3, 1))
        lists.add("second")
        lists.add("late", due_on=date(2026, 12, 18))
        assert lists.render_list("tasks") == (
            "Tasks\n"
            "#4 late [overdue, was due Fri 18 Dec]\n"
            "#2 later [due Mon 1 Mar 2027]\n"
            "#1 first\n"
            "#3 second"
        )
        assert lists.render_overview() == lists.render_list("tasks")

    def test_due_view_groups_every_list(self, lists: QuickLists) -> None:
        lists.add("essay", due_on=date(2027, 1, 14))
        lists.add("gifts", "shopping", due_on=NOW.date())
        lists.add("rent", due_on=date(2026, 12, 18))
        lists.add("form", due_on=date(2026, 12, 29))
        lists.add("no date")
        expected = (
            "Overdue\n#3 rent [overdue, was due Fri 18 Dec]\n\n"
            "Today\n#2 gifts (shopping) [due today]\n\n"
            "Next 7 days\n#4 form [due Tue 29 Dec]\n\n"
            "Later\n#1 essay [due Thu 14 Jan 2027]"
        )
        assert lists.handle_command("/due", "") == expected
        assert lists.handle_command("/list", "due") == expected

    def test_due_view_when_nothing_has_a_date(self, lists: QuickLists) -> None:
        lists.add("no date")
        assert "Nothing open has a due date" in lists.render_due()

    def test_a_list_already_called_due_still_works(self, lists: QuickLists) -> None:
        lists.repository.add(Kind.ITEM, "library book", "due")
        assert lists.add("rent", list_name="due").list_name == "due"
        assert lists.render_list("due") == "Due\n#1 library book\n#2 rent"

    def test_no_new_list_is_called_due(self, lists: QuickLists) -> None:
        assert "is not a list" in lists.handle_command("/add", "due: essay")
        assert lists.repository.list_entries(state=None) == []

    def test_the_day_changes_at_midnight_in_the_users_zone(
        self, lists: QuickLists, clock
    ) -> None:
        # 23:30 UTC on 30 June is 00:30 on 1 July in London.
        clock.current = datetime(2026, 6, 30, 23, 30, tzinfo=timezone.utc)
        assert lists.add_text("essay by today").entry.due_on == date(2026, 7, 1)


class TestTools:
    def test_add_with_a_due_date(self, tools: dict) -> None:
        result = tools["quick_list_add"].execute(title="essay", due="14 January")
        assert result.success
        assert result.content == (
            "Added #1 essay (tasks), due Thu 14 Jan 2027. "
            "This is a due date, so no notification will pop up."
        )
        assert result.metadata["entry"]["due_on"] == "2027-01-14"

    @pytest.mark.parametrize(
        ("title", "due", "stored", "day"),
        [
            # The model leaves the date in the title, or only there.
            ("essay by friday", "friday", "essay", FRIDAY),
            ("essay by friday", "", "essay", FRIDAY),
            ("essay by 5pm", "friday at 5pm", "essay by 5pm", FRIDAY),
            ("essay by friday at 5pm", "friday", "essay by 5pm", FRIDAY),
            ("essay", "friday morning", "essay in the morning", FRIDAY),
            # Words that are no day are kept.
            ("essay", "end of January", "essay by end of January", None),
            ("essay by end of January", "end of January", None, None),
            ("essay", "5pm", "essay by 5pm", None),
            ("essay by friday", "end of the week", "essay", FRIDAY),
            # A date the user does not want read.
            ("song by friday", "none", "song by friday", None),
        ],
    )
    def test_nothing_said_is_lost(
        self, tools: dict, title: str, due: str, stored: str | None, day
    ) -> None:
        result = tools["quick_list_add"].execute(title=title, due=due)
        assert result.success
        entry = result.metadata["entry"]
        assert entry["title"] == (stored or title)
        assert entry["due_on"] == (day.isoformat() if day else None)
        if due not in ("", "none") and day is None:
            assert "No due date was set" in result.content

    @pytest.mark.parametrize(
        "due", ["", "none", "None.", "no deadline", "N/A", "-", "not specified", "null"]
    )
    def test_no_deadline_in_the_models_words(self, tools: dict, due: str) -> None:
        result = tools["quick_list_add"].execute(title="oat milk", due=due)
        assert result.content == "Added #1 oat milk (tasks)"

    @pytest.mark.parametrize(
        ("title", "due", "has_date"),
        [
            ("book a table for 24 December", "24 December", False),
            ("dentist on Friday", "on friday", False),
            ("cake for friday, order by thursday", "thursday", True),
            ("pay rent friday", "friday", True),
            ("gift for Anna", "friday", True),
        ],
    )
    def test_a_day_in_the_title_is_not_a_deadline_as_well(
        self, tools: dict, title: str, due: str, has_date: bool
    ) -> None:
        result = tools["quick_list_add"].execute(title=title, due=due)
        assert (result.metadata["entry"]["due_on"] is not None) is has_date
        assert result.metadata["entry"]["title"].startswith(title.split(",")[0])

    def test_a_blank_title_is_refused_with_any_due_date(self, tools: dict) -> None:
        for due in ("", "friday", "end of January"):
            assert not tools["quick_list_add"].execute(title=" ", due=due).success

    def test_change_only_the_due_date(self, tools: dict) -> None:
        tools["quick_list_add"].execute(title="essay")
        change = tools["quick_list_rename"].execute
        assert change(number=1, due="friday").content == (
            "Due Fri 25 Dec: #1 essay (tasks). "
            "This is a due date, so no notification will pop up."
        )
        refused = change(number=1, due="end of term")
        assert not refused.success and "was not changed" in refused.content
        assert change(number=1, title="long essay").metadata["entry"]["due_on"]
        gone = change(number=1, due="none")
        assert gone.content == "No due date: #1 long essay (tasks)."
        assert not change(number=1).success

    def test_change_both(self, tools: dict) -> None:
        tools["quick_list_add"].execute(title="essay", due="friday")
        change = tools["quick_list_rename"].execute
        both = change(number=1, title="essay plan", due="tomorrow")
        assert both.content.startswith(
            "Renamed to #1 essay plan (tasks), due tomorrow (Wed 23 Dec)."
        )
        kept = change(number=1, title="essay", due="end of term")
        assert "still due tomorrow" in kept.content
        assert change(number=1, title="essay", due="none").content == (
            "Renamed to #1 essay (tasks)"
        )

    def test_show_what_is_due(self, tools: dict) -> None:
        tools["quick_list_add"].execute(title="essay", due="friday")
        shown = tools["quick_list_show"].execute(list="due")
        assert shown.content == "Next 7 days\n#1 essay [due Fri 25 Dec]"
