"""Collect new reels with a dedicated Instagram account through Playwright.

The browser uses a persistent Chrome profile, so the login survives between
runs. Reels are read from the page's own data store after loading normal
pages; Instagram's private API endpoints are never called directly. The only
actions taken on Instagram are reading and following creators from the
follow queue.

Playwright and keyring are imported lazily so the rest of IG Digest (the
collection, API and tools) works without them.
"""

from __future__ import annotations

import logging
import random
import re
import time
from importlib import resources
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from openjarvis.igdigest import follow
from openjarvis.igdigest.settings import IgDigestSettings

logger = logging.getLogger(__name__)

IG = "https://www.instagram.com"
CODE_RE = re.compile(r"/(?:reel|reels|p)/([A-Za-z0-9_-]{6,})")
LOGIN_INPUT = (
    'input[name="username"], input[name="email"], input[autocomplete="username"]'
)
LOGGED_IN = (
    'a[href^="/direct/inbox"], svg[aria-label="Home"], svg[aria-label="New post"]'
)
BLOCK_PHRASES = (
    "confirm it's you",
    "enter the code",
    "we suspended your account",
    "try again later",
    "your account has been disabled",
    "we restrict certain activity",
)


class Stop(Exception):
    """Instagram needs a person (security check, wrong password, action block)."""


def _script(name: str) -> str:
    return (
        resources.files("openjarvis.igdigest")
        .joinpath("data", name)
        .read_text(encoding="utf-8")
    )


def pause(lo: float, hi: float) -> None:
    time.sleep(random.uniform(lo, hi))


# ---------------------------------------------------------------- parsing


def reel_url(rid: str, video: bool = True) -> str:
    return f"{IG}/reel/{rid}/" if video else f"{IG}/p/{rid}/"


def parse_store_result(res: Dict[str, Any], source: str) -> List[Dict[str, Any]]:
    """Turn the output of ``store.js`` into candidate reels."""
    found: Dict[str, Dict[str, Any]] = {}
    for m in res.get("media") or []:
        rid = m.get("id")
        if not isinstance(rid, str) or not rid:
            continue
        found[rid] = {
            "id": rid,
            "video": bool(m.get("video")),
            "creator": m.get("creator"),
            "caption": m.get("caption") or "",
            "posted": m.get("posted"),
            "source": source,
        }
    for href in res.get("links") or []:
        match = CODE_RE.search(href or "")
        if match and match.group(1) not in found:
            found[match.group(1)] = {
                "id": match.group(1),
                "video": "/reel" in href,
                "creator": None,
                "caption": "",
                "posted": None,
                "source": source,
            }
    return list(found.values())


def parse_collect_result(res: Dict[str, Any], source: str) -> List[Dict[str, Any]]:
    """Turn the output of ``collect.js`` into candidate reels.

    Raises :class:`RuntimeError` when the script reported an error.
    """
    if res.get("error"):
        raise RuntimeError(str(res["error"]))
    out = []
    for r in res.get("reels") or []:
        rid = r.get("id")
        if not isinstance(rid, str) or not rid:
            continue
        out.append(
            {
                "id": rid,
                "video": True,
                "creator": r.get("creator"),
                "caption": r.get("caption") or "",
                "posted": r.get("posted"),
                "source": source,
            }
        )
    return out


def pick_new(
    candidates: Iterable[Dict[str, Any]], have: set[str], limit: int
) -> List[Dict[str, Any]]:
    """First *limit* candidates whose id is not in *have* (updates *have*)."""
    picked = []
    for c in candidates:
        if len(picked) >= limit:
            break
        if c["id"] in have:
            continue
        have.add(c["id"])
        picked.append(c)
    return picked


# ---------------------------------------------------------------- browser


class Browser:
    """A Playwright Chrome window on the persistent Instagram profile."""

    def __init__(self, settings: IgDigestSettings, *, show: bool = False) -> None:
        self.settings = settings
        self.show = show
        self._pw = None
        self.ctx = None
        self.page = None

    def __enter__(self) -> "Browser":
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:  # pragma: no cover - depends on install
            raise RuntimeError(
                "Playwright is not installed. Install it with: "
                "uv pip install playwright"
            ) from exc
        self.settings.browser_dir.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()
        pos = "--window-position=80,40" if self.show else "--window-position=-2600,0"
        self.ctx = self._pw.chromium.launch_persistent_context(
            str(self.settings.browser_dir),
            channel=self.settings.browser_channel or None,
            headless=False,
            locale="en-GB",
            timezone_id="Europe/London",
            viewport={"width": 1100, "height": 900},
            ignore_default_args=["--enable-automation"],
            args=[
                "--mute-audio",
                pos,
                "--window-size=1120,1000",
                # Keep rendering when the window is off-screen or the PC is
                # locked, otherwise Instagram stops loading more posts.
                "--disable-backgrounding-occluded-windows",
                "--disable-renderer-backgrounding",
                "--disable-background-timer-throttling",
            ],
        )
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.page.set_default_timeout(20000)
        return self

    def __exit__(self, *exc: Any) -> None:
        try:
            if self.ctx is not None:
                self.ctx.close()
        finally:
            if self._pw is not None:
                self._pw.stop()


def click_text(page, *texts: str, timeout: float = 1500) -> bool:
    """Click the first visible button or link whose text is exactly one of *texts*."""
    for t in texts:
        loc = page.get_by_role("button", name=t, exact=True)
        if loc.count() == 0:
            loc = page.locator(f'div[role="button"]:text-is("{t}"), a:text-is("{t}")')
        try:
            if loc.count() and loc.first.is_visible():
                loc.first.click(timeout=timeout)
                return True
        except Exception:
            pass
    return False


def has_button(page, text: str) -> bool:
    loc = page.get_by_role("button", name=text, exact=True)
    try:
        return loc.count() > 0 and loc.first.is_visible()
    except Exception:
        return False


def dismiss_popups(page) -> None:
    click_text(
        page,
        "Decline optional cookies",
        "Only allow essential cookies",
        "Allow all cookies",
    )
    click_text(page, "Not now", "Not Now")


def blocked_reason(url: str, body_text: str) -> Optional[str]:
    """Why Instagram needs a person, or None when the page looks normal."""
    if re.search(
        r"/(challenge|checkpoint|two_factor|suspended|accounts/suspended)", url
    ):
        return f"security check at {url}"
    body = body_text[:3000].lower()
    for phrase in BLOCK_PHRASES:
        if phrase in body:
            return f"Instagram says: {phrase!r} ({url})"
    return None


def check_blocked(page) -> None:
    reason = blocked_reason(page.url, page.locator("body").inner_text(timeout=5000))
    if reason:
        raise Stop(reason)


def saved_password(settings: IgDigestSettings, user: str) -> str:
    if not user:
        return ""
    try:
        import keyring
    except ImportError:
        return ""
    return keyring.get_password(settings.keyring_service, user) or ""


def store_password(settings: IgDigestSettings, user: str, password: str) -> None:
    import keyring

    keyring.set_password(settings.keyring_service, user, password)


def ensure_login(
    page, settings: IgDigestSettings, show: bool, log: Callable[[str], None]
) -> None:
    page.goto(IG + "/", wait_until="domcontentloaded")
    for _ in range(20):
        dismiss_popups(page)
        if page.locator(LOGGED_IN).count():
            check_blocked(page)
            log("session ok")
            return
        if page.locator(LOGIN_INPUT).count():
            break
        time.sleep(1)
    check_blocked(page)
    if not page.locator(LOGIN_INPUT).count():
        raise Stop(f"could not tell whether logged in at {page.url}")

    user = settings.account()["username"]
    pwd = saved_password(settings, user)
    if not user or not pwd:
        raise Stop("no saved login; run: jarvis igdigest login --setup")
    log("signing in")
    dismiss_popups(page)
    box = page.locator(LOGIN_INPUT).first
    box.click()
    box.press_sequentially(user, delay=random.randint(60, 140))
    pause(0.4, 1.0)
    pw_box = page.locator('input[name="password"], input[type="password"]').first
    pw_box.click()
    pw_box.press_sequentially(pwd, delay=random.randint(60, 140))
    pause(0.4, 1.0)
    pw_box.press("Enter")

    deadline = time.time() + (600 if show else 45)
    while time.time() < deadline:
        time.sleep(2)
        if "/accounts/onetap" in page.url:
            click_text(page, "Save info", "Save", "Save login info")
            continue
        dismiss_popups(page)
        if page.locator(LOGGED_IN).count():
            log("signed in")
            return
        text = page.locator("body").inner_text(timeout=5000)[:2000].lower()
        if any(
            p in text
            for p in (
                "password was incorrect",
                "incorrect password",
                "check your username",
            )
        ):
            raise Stop(
                "Instagram rejected the username or password; "
                "run: jarvis igdigest login --setup"
            )
        if not show:
            check_blocked(page)
    raise Stop("sign-in did not finish; run: jarvis igdigest login --show")


# ---------------------------------------------------------------- sources


def _scroll(page, times: int, up: bool = False) -> None:
    for _ in range(times):
        page.mouse.move(550, 450)
        page.mouse.wheel(0, -2500 if up else 2500)
        pause(2.0, 3.5)


def read_page(page, source: str) -> List[Dict[str, Any]]:
    return parse_store_result(page.evaluate(_script("store.js")), source)


def collect_saved(page, username: str) -> List[Dict[str, Any]]:
    page.goto(f"{IG}/{username}/saved/all-posts/", wait_until="domcontentloaded")
    pause(4, 6)
    check_blocked(page)
    out = {r["id"]: r for r in read_page(page, "saved")}
    for _ in range(3):
        _scroll(page, 1)
        out.update({r["id"]: r for r in read_page(page, "saved")})
    return list(out.values())


def open_dm_thread(
    page, account: Dict[str, str], log: Callable[[str], None]
) -> Optional[str]:
    """Open the DM thread with the main account. Returns the thread URL."""
    if account.get("dm_thread"):
        page.goto(account["dm_thread"], wait_until="domcontentloaded")
        pause(4, 6)
        if "/direct/t/" in page.url:
            return account["dm_thread"]
    main = account.get("main_account")
    if not main:
        return None
    page.goto(f"{IG}/{main}/", wait_until="domcontentloaded")
    pause(4, 6)
    dismiss_popups(page)
    if not click_text(page, "Message"):
        log(f"no Message button on @{main}'s profile")
        return None
    for _ in range(15):
        time.sleep(1)
        if "/direct/t/" in page.url:
            url = page.url.split("?")[0]
            log(f"found DM thread {url}")
            pause(3, 5)
            return url
    return None


def collect_dm(
    page, account: Dict[str, str], log: Callable[[str], None]
) -> tuple[List[Dict[str, Any]], Optional[str]]:
    thread = open_dm_thread(page, account, log)
    if not thread:
        log("DM source skipped (no thread with the main account)")
        return [], None
    check_blocked(page)
    dismiss_popups(page)
    out = {r["id"]: r for r in read_page(page, "dm")}
    # Newest messages are at the bottom; scroll up a little for older shares.
    for _ in range(3):
        _scroll(page, 1, up=True)
        out.update({r["id"]: r for r in read_page(page, "dm")})
    return list(out.values()), thread


def collect_feed(
    page, url: str, source: str, calls: int, log: Callable[[str], None]
) -> List[Dict[str, Any]]:
    page.goto(url, wait_until="domcontentloaded")
    pause(4, 6)
    check_blocked(page)
    js = _script("collect.js")
    out: Dict[str, Dict[str, Any]] = {}
    for _ in range(calls):
        res = page.evaluate(js)
        try:
            reels = parse_collect_result(res, source)
        except RuntimeError as exc:
            log(f"{source}: {exc}")
            break
        log(f"{source}: {len(reels)} reels, drawn={res.get('drawn')}")
        for r in reels:
            out[r["id"]] = r
    return list(out.values())


def follow_from_queue(
    page, settings: IgDigestSettings, log: Callable[[str], None]
) -> List[str]:
    """Follow up to ``max_follows`` creators from the top of the queue."""
    handles = follow.next_handles(settings.follow_queue_path, settings.max_follows)
    done: List[str] = []
    gone: List[str] = []
    for i, h in enumerate(handles):
        if i:
            pause(30, 45)
        page.goto(f"{IG}/{h}/", wait_until="domcontentloaded")
        pause(4, 6)
        check_blocked(page)
        body = page.locator("body").inner_text()[:3000]
        if (
            "Sorry, this page isn't available" in body
            or "Profile isn't available" in body
        ):
            gone.append(h)
            continue
        if has_button(page, "Following"):
            done.append(h)  # already followed; never click this button (it unfollows)
            continue
        if not click_text(page, "Follow"):
            continue
        pause(3, 4)
        if (
            has_button(page, "Requested")
            or "Try again later" in page.locator("body").inner_text()[:3000]
        ):
            log(f"follow of @{h} looks blocked; stopping follows for today")
            break
        if has_button(page, "Following"):
            done.append(h)
            log(f"followed @{h}")
    follow.record_follows(
        settings.follow_queue_path, settings.followed_path, done, gone
    )
    return done


def collect(
    settings: IgDigestSettings,
    have: set[str],
    log: Callable[[str], None],
    on_dm_thread: Callable[[str], None] | None = None,
) -> Dict[str, Any]:
    """Sign in, follow queued creators and gather up to ``max_new`` new reels.

    Raises :class:`Stop` when Instagram needs a person.
    """
    account = settings.account()
    picked: List[Dict[str, Any]] = []
    follows: List[str] = []
    with Browser(settings) as b:
        page = b.page
        ensure_login(page, settings, show=False, log=log)
        try:
            follows = follow_from_queue(page, settings, log)
        except Stop:
            raise
        except Exception as exc:  # following is optional
            log(f"follow step failed: {exc}")
        for src in settings.sources:
            if len(picked) >= settings.max_new:
                break
            try:
                if src == "dm":
                    got, thread = collect_dm(page, account, log)
                    if thread and thread != account.get("dm_thread"):
                        account["dm_thread"] = thread
                        if on_dm_thread:
                            on_dm_thread(thread)
                elif src == "saved":
                    if not account.get("username"):
                        continue
                    got = collect_saved(page, account["username"])
                elif src == "following":
                    got = collect_feed(
                        page, f"{IG}/?variant=following", "following", 2, log
                    )
                elif src == "reels":
                    got = collect_feed(page, f"{IG}/reels/", "reels", 2, log)
                else:
                    continue
            except Stop:
                raise
            except Exception as exc:
                log(f"{src} failed: {type(exc).__name__}: {exc}")
                continue
            new = pick_new(got, have, settings.max_new - len(picked))
            log(f"{src}: {len(got)} found, {len(new)} new")
            picked.extend(new)
    return {"picked": picked, "followed": follows}


def login(settings: IgDigestSettings, show: bool, log: Callable[[str], None]) -> None:
    with Browser(settings, show=show) as b:
        ensure_login(b.page, settings, show, log)


def probe(
    settings: IgDigestSettings, url: str, out_dir: Path, log: Callable[[str], None]
) -> Dict[str, Any]:
    """Save a screenshot and the HTML of a page, for fixing selectors."""
    from datetime import datetime

    with Browser(settings) as b:
        ensure_login(b.page, settings, show=False, log=log)
        b.page.goto(url, wait_until="domcontentloaded")
        pause(6, 8)
        stamp = datetime.now().strftime("%H%M%S")
        out_dir.mkdir(parents=True, exist_ok=True)
        b.page.screenshot(path=str(out_dir / f"probe-{stamp}.png"))
        (out_dir / f"probe-{stamp}.html").write_text(b.page.content(), encoding="utf-8")
        return {"url": b.page.url, "found": read_page(b.page, "probe")[:40]}


__all__ = [
    "Browser",
    "Stop",
    "blocked_reason",
    "collect",
    "login",
    "parse_collect_result",
    "parse_store_result",
    "pick_new",
    "probe",
    "reel_url",
    "store_password",
]
