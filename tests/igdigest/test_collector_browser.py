"""Collector browser flows driven through a scripted fake page (no browser)."""

from __future__ import annotations

import sys
from types import ModuleType, SimpleNamespace

import pytest

from openjarvis.igdigest import collector, follow

IG = collector.IG


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def time(self) -> float:
        return self.now


class Loc:
    def __init__(self, page, sel=None, button=None) -> None:
        self.page, self.sel, self.button = page, sel, button

    @property
    def first(self):
        return self

    def count(self) -> int:
        if self.button is not None:
            return 1 if self.button in self.page.buttons else 0
        value = self.page.counts.get(self.sel, 0)
        return value() if callable(value) else value

    def is_visible(self) -> bool:
        if self.page.visible_error:
            raise RuntimeError("detached")
        return True

    def click(self, timeout=None) -> None:
        if self.button is not None:
            self.page.clicked.append(self.button)
            self.page.on_click(self.button)
        else:
            self.page.clicked.append(self.sel)

    def inner_text(self, timeout=None) -> str:
        return self.page.body()

    def press_sequentially(self, text, delay=0) -> None:
        self.page.typed.append(text)

    def press(self, key) -> None:
        self.page.pressed.append(key)
        self.page.on_press(key)


class FakePage:
    def __init__(self) -> None:
        self.url = ""
        self.counts: dict = {}
        self.buttons: set[str] = set()
        self.page_buttons: dict[str, set[str]] = {}
        self.visible_error = False
        self.clicked: list[str] = []
        self.typed: list[str] = []
        self.pressed: list[str] = []
        self.visited: list[str] = []
        self.redirects: dict[str, str] = {}
        self.body = lambda: "Home feed"
        self.eval_fn = lambda js: {}
        self.on_click = lambda name: None
        self.on_press = lambda key: None
        self.mouse = SimpleNamespace(
            move=lambda x, y: None, wheel=lambda dx, dy: self.wheels.append(dy)
        )
        self.wheels: list[int] = []
        self.shots: list[str] = []

    def goto(self, url, wait_until=None) -> None:
        self.visited.append(url)
        self.url = self.redirects.get(url, url)
        if self.page_buttons:
            self.buttons = set(self.page_buttons.get(self.url, ()))

    def locator(self, sel):
        return Loc(self, sel)

    def get_by_role(self, role, name=None, exact=False):
        return Loc(self, button=name)

    def evaluate(self, js):
        return self.eval_fn(js)

    def screenshot(self, path) -> None:
        self.shots.append(path)
        with open(path, "wb") as fh:
            fh.write(b"png")

    def content(self) -> str:
        return "<html>page</html>"

    def set_default_timeout(self, ms) -> None:
        pass


@pytest.fixture()
def clock(monkeypatch):
    c = FakeClock()
    monkeypatch.setattr(collector, "time", c)
    monkeypatch.setattr(collector, "pause", lambda lo, hi: None)
    return c


@pytest.fixture()
def page():
    return FakePage()


def logger():
    lines: list[str] = []
    return lines, lines.append


# ------------------------------------------------------------ small helpers


def test_pause_sleeps_within_range(monkeypatch):
    slept = []
    monkeypatch.setattr(collector.time, "sleep", slept.append)
    collector.pause(1.0, 2.0)
    assert 1.0 <= slept[0] <= 2.0


def test_parse_store_result_ignores_bad_entries():
    res = {
        "media": [{"id": ""}, {"id": 5}, {"id": "GoodOne01", "video": 1}],
        "links": [None, "/p/GoodOne01/", "/nothing/here"],
    }
    found = collector.parse_store_result(res, "saved")
    assert [r["id"] for r in found] == ["GoodOne01"]
    assert found[0]["video"] is True
    assert collector.parse_store_result({}, "saved") == []


def test_parse_collect_result_skips_bad_ids():
    res = {"reels": [{"id": None}, {"id": "Reel0001", "caption": None}]}
    out = collector.parse_collect_result(res, "reels")
    assert [r["id"] for r in out] == ["Reel0001"]
    assert out[0]["caption"] == ""


def test_blocked_reason_phrase_mentions_url():
    msg = collector.blocked_reason(IG + "/", "Please enter the code we sent")
    assert "enter the code" in msg and IG in msg


def test_check_blocked_raises_stop(page):
    page.url = IG + "/challenge/x/"
    with pytest.raises(collector.Stop, match="security check"):
        collector.check_blocked(page)
    page.url = IG + "/"
    collector.check_blocked(page)


def test_click_text_clicks_button(page):
    page.buttons = {"Not now"}
    assert collector.click_text(page, "Missing", "Not now") is True
    assert page.clicked == ["Not now"]


def test_click_text_falls_back_to_div_or_link(page):
    page.counts = {'div[role="button"]:text-is("Message"), a:text-is("Message")': 1}
    assert collector.click_text(page, "Message") is True


def test_click_text_returns_false_when_missing_or_failing(page):
    assert collector.click_text(page, "Nope") is False
    page.buttons = {"Nope"}
    page.visible_error = True
    assert collector.click_text(page, "Nope") is False


def test_has_button(page):
    page.buttons = {"Following"}
    assert collector.has_button(page, "Following") is True
    assert collector.has_button(page, "Follow") is False
    page.visible_error = True
    assert collector.has_button(page, "Following") is False


def test_dismiss_popups_clicks_cookie_and_not_now(page):
    page.buttons = {"Only allow essential cookies", "Not Now"}
    collector.dismiss_popups(page)
    assert page.clicked == ["Only allow essential cookies", "Not Now"]


# ----------------------------------------------------------------- passwords


def test_saved_password_paths(settings, monkeypatch):
    assert collector.saved_password(settings, "") == ""
    fake = ModuleType("keyring")
    fake.get_password = lambda service, user: "secret" if user == "me" else None
    monkeypatch.setitem(sys.modules, "keyring", fake)
    assert collector.saved_password(settings, "me") == "secret"
    assert collector.saved_password(settings, "other") == ""
    monkeypatch.setitem(sys.modules, "keyring", None)
    assert collector.saved_password(settings, "me") == ""


def test_store_password_uses_service_name(settings, monkeypatch):
    calls = []
    fake = ModuleType("keyring")
    fake.set_password = lambda *a: calls.append(a)
    monkeypatch.setitem(sys.modules, "keyring", fake)
    collector.store_password(settings, "me", "pw")
    assert calls == [(settings.keyring_service, "me", "pw")]


# ------------------------------------------------------------- ensure_login


def test_ensure_login_existing_session(page, settings, clock):
    page.counts = {collector.LOGGED_IN: 1}
    lines, log = logger()
    collector.ensure_login(page, settings, False, log)
    assert lines == ["session ok"]
    assert page.visited == [IG + "/"]


def test_ensure_login_blocked_after_session_found(page, settings, clock):
    page.counts = {collector.LOGGED_IN: 1}
    page.url = IG + "/"
    page.redirects = {IG + "/": IG + "/challenge/1/"}
    with pytest.raises(collector.Stop, match="security check"):
        collector.ensure_login(page, settings, False, logger()[1])


def test_ensure_login_unknown_page(page, settings, clock):
    with pytest.raises(collector.Stop, match="could not tell"):
        collector.ensure_login(page, settings, False, logger()[1])


def test_ensure_login_without_saved_credentials(page, settings, clock, monkeypatch):
    page.counts = {collector.LOGIN_INPUT: 1}
    monkeypatch.setattr(collector, "saved_password", lambda s, u: "")
    with pytest.raises(collector.Stop, match="no saved login"):
        collector.ensure_login(page, settings, False, logger()[1])


def _login_page(page, settings, monkeypatch):
    settings.username = "sample_collector"
    state = {"in": False}
    page.counts = {
        collector.LOGGED_IN: lambda: 1 if state["in"] else 0,
        collector.LOGIN_INPUT: 1,
    }
    monkeypatch.setattr(collector, "saved_password", lambda s, u: "pw123")
    return state


def test_ensure_login_signs_in(page, settings, clock, monkeypatch):
    state = _login_page(page, settings, monkeypatch)
    page.on_press = lambda key: state.update({"in": True})
    lines, log = logger()
    collector.ensure_login(page, settings, False, log)
    assert page.typed == ["sample_collector", "pw123"]
    assert page.pressed == ["Enter"]
    assert lines == ["signing in", "signed in"]


def test_ensure_login_saves_login_info_prompt(page, settings, clock, monkeypatch):
    state = _login_page(page, settings, monkeypatch)
    page.buttons = {"Save info"}
    page.on_press = lambda key: setattr(page, "url", IG + "/accounts/onetap/")

    def on_click(name):
        state["in"] = True
        page.url = IG + "/"

    page.on_click = on_click
    collector.ensure_login(page, settings, False, logger()[1])
    assert "Save info" in page.clicked


def test_ensure_login_wrong_password(page, settings, clock, monkeypatch):
    _login_page(page, settings, monkeypatch)
    page.on_press = lambda key: setattr(
        page, "body", lambda: "Sorry, your password was incorrect."
    )
    with pytest.raises(collector.Stop, match="rejected the username or password"):
        collector.ensure_login(page, settings, False, logger()[1])


def test_ensure_login_times_out(page, settings, clock, monkeypatch):
    _login_page(page, settings, monkeypatch)
    with pytest.raises(collector.Stop, match="did not finish"):
        collector.ensure_login(page, settings, False, logger()[1])
    assert clock.now < 1000 + 600


def test_ensure_login_blocked_while_signing_in(page, settings, clock, monkeypatch):
    _login_page(page, settings, monkeypatch)
    page.on_press = lambda key: setattr(
        page, "body", lambda: "We suspended your account"
    )
    with pytest.raises(collector.Stop, match="suspended"):
        collector.ensure_login(page, settings, False, logger()[1])


def test_ensure_login_show_waits_longer(page, settings, clock, monkeypatch):
    _login_page(page, settings, monkeypatch)
    with pytest.raises(collector.Stop, match="did not finish"):
        collector.ensure_login(page, settings, True, logger()[1])
    assert clock.now >= 1000 + 600


# ------------------------------------------------------------------ sources

STORE = {
    "media": [{"id": "Saved00001", "video": True, "creator": "c1"}],
    "links": ["/reel/Linked0002/"],
}


def test_read_page_and_collect_saved(page, clock):
    page.eval_fn = lambda js: STORE
    got = collector.collect_saved(page, "me")
    assert page.visited == [IG + "/me/saved/all-posts/"]
    assert sorted(r["id"] for r in got) == ["Linked0002", "Saved00001"]
    assert all(r["source"] == "saved" for r in got)
    assert page.wheels == [2500, 2500, 2500]


def test_collect_saved_blocked(page, clock):
    page.redirects = {IG + "/me/saved/all-posts/": IG + "/accounts/suspended/"}
    with pytest.raises(collector.Stop):
        collector.collect_saved(page, "me")


def test_open_dm_thread_reuses_saved_thread(page, clock):
    thread = IG + "/direct/t/123/"
    url = collector.open_dm_thread(page, {"dm_thread": thread}, logger()[1])
    assert url == thread


def test_open_dm_thread_without_main_account(page, clock):
    account = {"dm_thread": IG + "/direct/inbox/", "main_account": ""}
    assert collector.open_dm_thread(page, account, logger()[1]) is None


def test_open_dm_thread_finds_thread_after_message_click(page, clock):
    page.buttons = {"Message"}
    page.on_click = lambda name: setattr(page, "url", IG + "/direct/t/55/?a=1")
    lines, log = logger()
    url = collector.open_dm_thread(page, {"main_account": "boss"}, log)
    assert url == IG + "/direct/t/55/"
    assert page.visited == [IG + "/boss/"]
    assert lines == [f"found DM thread {url}"]


def test_open_dm_thread_no_message_button(page, clock):
    lines, log = logger()
    assert collector.open_dm_thread(page, {"main_account": "boss"}, log) is None
    assert "no Message button on @boss's profile" in lines[0]


def test_open_dm_thread_never_opens(page, clock):
    page.buttons = {"Message"}
    assert collector.open_dm_thread(page, {"main_account": "boss"}, logger()[1]) is None


def test_collect_dm_skipped_without_thread(page, clock):
    lines, log = logger()
    assert collector.collect_dm(page, {}, log) == ([], None)
    assert "DM source skipped" in lines[-1]


def test_collect_dm_reads_thread(page, clock):
    thread = IG + "/direct/t/9/"
    page.eval_fn = lambda js: STORE
    got, url = collector.collect_dm(page, {"dm_thread": thread}, logger()[1])
    assert url == thread
    assert {r["id"] for r in got} == {"Saved00001", "Linked0002"}
    assert all(r["source"] == "dm" for r in got)
    assert page.wheels == [-2500] * 3


def test_collect_feed_collects_and_logs(page, clock):
    page.eval_fn = lambda js: {
        "reels": [{"id": "FeedReel01"}, {"id": "FeedReel02"}],
        "drawn": 4,
    }
    lines, log = logger()
    got = collector.collect_feed(page, IG + "/reels/", "reels", 2, log)
    assert [r["id"] for r in got] == ["FeedReel01", "FeedReel02"]
    assert lines == ["reels: 2 reels, drawn=4"] * 2


def test_collect_feed_stops_on_script_error(page, clock):
    page.eval_fn = lambda js: {"error": "logged out"}
    lines, log = logger()
    assert collector.collect_feed(page, IG + "/reels/", "reels", 3, log) == []
    assert lines == ["reels: logged out"]


# ------------------------------------------------------------ follow queue


def _queue(settings, handles):
    settings.follow_queue_path.write_text("\n".join(handles) + "\n", encoding="utf-8")


def test_follow_from_queue_mixed_outcomes(page, settings, clock):
    settings.max_follows = 5
    _queue(settings, ["gone_one", "already_one", "fresh_one", "nobutton_one"])
    bodies = {
        IG + "/gone_one/": "Sorry, this page isn't available.",
        IG + "/already_one/": "profile",
        IG + "/fresh_one/": "profile",
        IG + "/nobutton_one/": "profile",
    }
    page.body = lambda: bodies[page.url]

    page.page_buttons = {
        IG + "/already_one/": {"Following"},
        IG + "/fresh_one/": {"Follow"},
    }

    def on_click(name):
        if name == "Follow":
            page.buttons.discard("Follow")
            page.buttons.add("Following")

    page.on_click = on_click
    lines, log = logger()
    done = collector.follow_from_queue(page, settings, log)
    assert done == ["already_one", "fresh_one"]
    assert "followed @fresh_one" in lines
    assert follow.queued(settings.follow_queue_path) == ["nobutton_one"]
    assert "fresh_one" in follow.followed(settings.followed_path)


def test_follow_from_queue_stops_when_blocked(page, settings, clock):
    settings.max_follows = 3
    _queue(settings, ["first_one", "second_one"])
    page.buttons = {"Follow"}
    page.body = lambda: "profile"

    def on_click(name):
        page.buttons.discard("Follow")
        page.buttons.add("Requested")

    page.on_click = on_click
    lines, log = logger()
    done = collector.follow_from_queue(page, settings, log)
    assert done == []
    assert page.visited == [IG + "/first_one/"]
    assert "looks blocked" in lines[-1]


def test_follow_from_queue_try_again_later(page, settings, clock):
    settings.max_follows = 3
    _queue(settings, ["first_one"])
    page.buttons = {"Follow"}
    texts = iter(["profile", "profile", "Try again later"])
    page.body = lambda: next(texts, "Try again later")
    lines, log = logger()
    assert collector.follow_from_queue(page, settings, log) == []
    assert "looks blocked" in lines[-1]


def test_follow_from_queue_empty(page, settings, clock):
    assert collector.follow_from_queue(page, settings, logger()[1]) == []
    assert page.visited == []


# ------------------------------------------------------------------ browser


class FakeContext:
    def __init__(self, pages) -> None:
        self.pages = pages
        self.closed = False
        self.new = FakePage()

    def new_page(self):
        return self.new

    def close(self) -> None:
        self.closed = True


def _fake_playwright(monkeypatch, ctx):
    launched = {}
    pw = SimpleNamespace(stopped=False)

    def launch(path, **kw):
        launched.update(path=path, **kw)
        return ctx

    pw.chromium = SimpleNamespace(launch_persistent_context=launch)
    pw.stop = lambda: setattr(pw, "stopped", True)
    mod = ModuleType("playwright.sync_api")
    mod.sync_playwright = lambda: SimpleNamespace(start=lambda: pw)
    monkeypatch.setitem(sys.modules, "playwright", ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", mod)
    return pw, launched


def test_browser_launches_hidden_and_cleans_up(settings, monkeypatch):
    existing = FakePage()
    ctx = FakeContext([existing])
    pw, launched = _fake_playwright(monkeypatch, ctx)
    with collector.Browser(settings) as b:
        assert b.page is existing
    assert ctx.closed and pw.stopped
    assert launched["path"] == str(settings.browser_dir)
    assert "--window-position=-2600,0" in launched["args"]
    assert "--mute-audio" in launched["args"]
    assert settings.browser_dir.is_dir()


def test_browser_show_opens_new_page(settings, monkeypatch):
    ctx = FakeContext([])
    pw, launched = _fake_playwright(monkeypatch, ctx)
    with collector.Browser(settings, show=True) as b:
        assert b.page is ctx.new
    assert "--window-position=80,40" in launched["args"]


def test_browser_exit_stops_playwright_even_if_close_fails(settings, monkeypatch):
    ctx = FakeContext([FakePage()])

    def boom():
        raise RuntimeError("close failed")

    ctx.close = boom
    pw, _ = _fake_playwright(monkeypatch, ctx)
    with pytest.raises(RuntimeError, match="close failed"):
        with collector.Browser(settings):
            pass
    assert pw.stopped


class FakeBrowser:
    def __init__(self, page) -> None:
        self.page = page

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        pass


@pytest.fixture()
def wired(monkeypatch, page, settings, clock):
    settings.username = "me"
    monkeypatch.setattr(collector, "Browser", lambda s, show=False: FakeBrowser(page))
    monkeypatch.setattr(collector, "ensure_login", lambda *a, **k: None)
    monkeypatch.setattr(collector, "follow_from_queue", lambda *a: ["f1"])
    return page


def _cands(prefix, n):
    return [{"id": f"{prefix}{i:04d}", "video": True} for i in range(n)]


def test_collect_gathers_sources_and_remembers_thread(wired, settings, monkeypatch):
    settings.sources = ["dm", "saved", "following", "reels", "unknown"]
    settings.max_new = 100
    monkeypatch.setattr(
        collector,
        "collect_dm",
        lambda p, a, log: (_cands("dm", 2), IG + "/direct/t/1/"),
    )
    monkeypatch.setattr(collector, "collect_saved", lambda p, u: _cands("sv", 2))
    monkeypatch.setattr(
        collector, "collect_feed", lambda p, url, src, n, log: _cands(src, 1)
    )
    threads = []
    have = {"dm0000"}
    lines, log = logger()
    res = collector.collect(settings, have, log, on_dm_thread=threads.append)
    assert res["followed"] == ["f1"]
    assert [r["id"] for r in res["picked"]] == [
        "dm0001",
        "sv0000",
        "sv0001",
        "following0000",
        "reels0000",
    ]
    assert threads == [IG + "/direct/t/1/"]
    assert "dm: 2 found, 1 new" in lines


def test_collect_respects_max_new(wired, settings, monkeypatch):
    settings.sources = ["saved", "reels"]
    settings.max_new = 2
    monkeypatch.setattr(collector, "collect_saved", lambda p, u: _cands("sv", 5))

    def feed(*a):
        raise AssertionError("second source must not run")

    monkeypatch.setattr(collector, "collect_feed", feed)
    res = collector.collect(settings, set(), logger()[1])
    assert len(res["picked"]) == 2


def test_collect_skips_saved_without_username(wired, settings, monkeypatch):
    settings.username = ""
    settings.sources = ["saved"]
    monkeypatch.setattr(
        collector, "collect_saved", lambda p, u: pytest.fail("no username")
    )
    assert collector.collect(settings, set(), logger()[1])["picked"] == []


def test_collect_logs_source_failure_and_continues(wired, settings, monkeypatch):
    settings.sources = ["saved", "reels"]

    def bad(p, u):
        raise ValueError("boom")

    monkeypatch.setattr(collector, "collect_saved", bad)
    monkeypatch.setattr(collector, "collect_feed", lambda *a: _cands("rl", 1))
    lines, log = logger()
    res = collector.collect(settings, set(), log)
    assert "saved failed: ValueError: boom" in lines
    assert [r["id"] for r in res["picked"]] == ["rl0000"]


def test_collect_source_stop_propagates(wired, settings, monkeypatch):
    settings.sources = ["reels"]

    def stop(*a):
        raise collector.Stop("check")

    monkeypatch.setattr(collector, "collect_feed", stop)
    with pytest.raises(collector.Stop):
        collector.collect(settings, set(), logger()[1])


def test_collect_follow_failure_is_not_fatal(wired, settings, monkeypatch):
    settings.sources = []

    def bad(*a):
        raise RuntimeError("no follow")

    monkeypatch.setattr(collector, "follow_from_queue", bad)
    lines, log = logger()
    res = collector.collect(settings, set(), log)
    assert res == {"picked": [], "followed": []}
    assert "follow step failed: no follow" in lines


def test_collect_follow_stop_propagates(wired, settings, monkeypatch):
    def stop(*a):
        raise collector.Stop("blocked")

    monkeypatch.setattr(collector, "follow_from_queue", stop)
    with pytest.raises(collector.Stop):
        collector.collect(settings, set(), logger()[1])


def test_collect_keeps_known_thread_unannounced(wired, settings, monkeypatch):
    settings.dm_thread = IG + "/direct/t/1/"
    settings.sources = ["dm"]
    monkeypatch.setattr(
        collector, "collect_dm", lambda p, a, log: ([], IG + "/direct/t/1/")
    )
    threads = []
    collector.collect(settings, set(), logger()[1], on_dm_thread=threads.append)
    assert threads == []


def test_login_runs_ensure_login(monkeypatch, page, settings):
    seen = {}
    monkeypatch.setattr(
        collector,
        "Browser",
        lambda s, show=False: seen.update(show=show) or FakeBrowser(page),
    )
    monkeypatch.setattr(
        collector, "ensure_login", lambda p, s, show, log: seen.update(page=p)
    )
    collector.login(settings, True, logger()[1])
    assert seen == {"show": True, "page": page}


def test_probe_saves_screenshot_and_html(wired, settings, tmp_path):
    wired.eval_fn = lambda js: STORE
    wired.url = IG + "/explore/"
    out = tmp_path / "probes"
    res = collector.probe(settings, IG + "/explore/", out, logger()[1])
    assert res["url"] == IG + "/explore/"
    assert {r["id"] for r in res["found"]} == {"Saved00001", "Linked0002"}
    names = sorted(p.suffix for p in out.iterdir())
    assert names == [".html", ".png"]
    html = next(out.glob("probe-*.html"))
    assert html.read_text(encoding="utf-8") == "<html>page</html>"
