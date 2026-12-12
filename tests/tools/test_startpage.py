"""Tests for the start page tool. Supabase is replaced by an in-memory fake."""

from __future__ import annotations

import copy
import json

import httpx
import pytest

from openjarvis.core.types import ToolCall
from openjarvis.security.capabilities import DEFAULT_TOOL_CAPABILITIES
from openjarvis.tools import startpage as sp
from openjarvis.tools._stubs import ToolExecutor

STATE = {
    "schemaVersion": 1,
    "pages": [{"id": "home", "name": "Home"}, {"id": "p2", "name": "Uni"}],
    "groups": {
        "ai": {"id": "ai", "name": "AI", "bookmarkIds": ["b1"]},
        "note": {"id": "note", "kind": "note", "name": "Note", "bookmarkIds": []},
        "uni": {"id": "uni", "name": "Lectures", "page": "p2", "bookmarkIds": []},
        "fun": {"id": "fun", "name": "\U0001f3a8 webdev", "bookmarkIds": []},
    },
    "bookmarks": {"b1": {"id": "b1", "title": "Chat", "url": "https://chat.example/"}},
    "groupOrder": ["ai", "note", "uni", "fun"],
    "theme": {"kept": True},
}


# ---------------------------------------------------------------------------
# Pure helpers (ported from the buddy's TypeScript tests)
# ---------------------------------------------------------------------------


def test_list_link_groups_skips_notes_and_names_pages():
    assert sp.list_link_groups(STATE) == [
        sp.LinkGroup("ai", "AI", "Home", 1),
        sp.LinkGroup("uni", "Lectures", "Uni", 0),
        sp.LinkGroup("fun", "\U0001f3a8 webdev", "Home", 0),
    ]
    no_pages = {k: v for k, v in STATE.items() if k != "pages"}
    assert all(g.page == "Home" for g in sp.list_link_groups(no_pages))


def test_add_bookmark_appends_and_keeps_everything_else():
    bookmark = {"id": "b2", "title": "Moodle", "url": "https://moodle.example/"}
    nxt = sp.add_bookmark_to_state(STATE, "uni", bookmark)
    assert nxt["groups"]["uni"]["bookmarkIds"] == ["b2"]
    assert nxt["bookmarks"]["b2"]["title"] == "Moodle"
    assert nxt["groups"]["ai"] is STATE["groups"]["ai"]
    assert nxt["theme"] == {"kept": True}
    assert STATE["groups"]["uni"]["bookmarkIds"] == []


def test_add_bookmark_refuses_notes_and_duplicate_ids():
    with pytest.raises(sp.StartpageError):
        sp.add_bookmark_to_state(STATE, "note", {"id": "x", "title": "t", "url": "u"})
    with pytest.raises(sp.StartpageError):
        sp.add_bookmark_to_state(STATE, "ai", {"id": "b1", "title": "t", "url": "u"})


def test_find_existing_ignores_trailing_slash_and_case():
    found = sp.find_existing_bookmark(STATE, "https://CHAT.example")
    assert found is not None and found[1]["name"] == "AI"
    assert sp.find_existing_bookmark(STATE, "https://other.example") is None


def test_normalise_url():
    assert sp.normalise_url("example.com/path") == "https://example.com/path"
    assert sp.normalise_url("http://a.b") == "http://a.b/"
    assert (
        sp.normalise_url("HTTPS://Example.COM:443/x?q=1") == "https://example.com/x?q=1"
    )
    assert sp.normalise_url("http://a.b:8080") == "http://a.b:8080/"
    for bad in ("file:///c:/x", "", "https://bad host", "javascript://x"):
        with pytest.raises(sp.StartpageError):
            sp.normalise_url(bad)


def test_match_group_by_hint():
    groups = sp.list_link_groups(STATE)
    assert sp.match_group_by_hint(groups, "ai").id == "ai"
    assert sp.match_group_by_hint(groups, "the lectures group").id == "uni"
    assert sp.match_group_by_hint(groups, "webdev").id == "fun"
    assert sp.match_group_by_hint(groups, "zzz") is None
    assert sp.match_group_by_hint(groups, None) is None


def test_parse_group_choice():
    groups = sp.list_link_groups(STATE)
    assert sp.parse_group_choice("The best group is uni.", groups).id == "uni"
    assert sp.parse_group_choice('"fun"', groups).id == "fun"
    assert sp.parse_group_choice("Lectures", groups).id == "uni"
    assert sp.parse_group_choice("nothing fits", groups) is None


def test_title_from_html():
    html = '<title>A &amp; B</title><meta property="og:title" content="Open Graph">'
    assert sp.title_from_html(html) == "Open Graph"
    assert (
        sp.title_from_html("<html><title>\n  Hello &quot;there&quot;  </title>")
        == 'Hello "there"'
    )
    assert sp.title_from_html("<p>no title</p>") is None


def test_code_from_redirect_location():
    assert (
        sp.code_from_redirect_location(f"{sp.REDIRECT_URL}?code=abc-123") == "abc-123"
    )
    assert (
        sp.code_from_redirect_location("https://site.example/#code=xyz&type=magiclink")
        == "xyz"
    )
    assert sp.code_from_redirect_location(None) is None
    assert (
        sp.code_from_redirect_location("https://site.example/?error_description=x")
        is None
    )
    assert sp.code_from_redirect_location("not a url") is None


def test_fetch_title_falls_back_to_host():
    def handler(request):
        if request.url.host == "ok.example":
            return httpx.Response(200, text="<title>Fine page</title>")
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert sp.fetch_title("https://ok.example/", client) == "Fine page"
    assert sp.fetch_title("https://www.gone.example/", client) == "gone.example"


# ---------------------------------------------------------------------------
# Fake Supabase
# ---------------------------------------------------------------------------


class MemoryStore:
    def __init__(self):
        self.data: dict[str, str] = {}

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value):
        self.data[key] = value

    def delete(self, key):
        self.data.pop(key, None)


class FakeSupabase:
    """Just enough of GoTrue and PostgREST for the client."""

    def __init__(self):
        self.version = 7
        self.state = copy.deepcopy(STATE)
        self.requests: list[httpx.Request] = []
        self.concurrent_saves = 0  # bump the version before the next N saves
        self.refresh_ok = True

    def session_payload(self, token="access-1"):
        return {
            "access_token": token,
            "refresh_token": "refresh-1",
            "expires_in": 3600,
            "user": {"id": "user-1", "email": "me@example.com"},
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/auth/v1/verify-link":  # the emailed link needs no key
            location = f"{sp.REDIRECT_URL}?code=link-code"
            return httpx.Response(303, headers={"location": location})
        assert request.headers["apikey"] == "anon-key"
        if path == "/auth/v1/otp":
            body = json.loads(request.content)
            assert body["create_user"] is False
            assert body["code_challenge_method"] == "s256"
            assert request.url.params["redirect_to"] == sp.REDIRECT_URL
            return httpx.Response(200, json={})
        if path == "/auth/v1/verify":
            body = json.loads(request.content)
            if body["token"] != "123456":
                return httpx.Response(
                    403, json={"msg": "Token has expired or is invalid"}
                )
            return httpx.Response(200, json=self.session_payload())
        if path == "/auth/v1/token":
            grant = request.url.params["grant_type"]
            body = json.loads(request.content)
            if grant == "pkce":
                assert body["auth_code"] == "link-code"
                assert body["code_verifier"]
                return httpx.Response(200, json=self.session_payload("access-pkce"))
            if grant == "refresh_token":
                if not self.refresh_ok:
                    return httpx.Response(400, json={"error_description": "revoked"})
                return httpx.Response(200, json=self.session_payload("access-2"))
        if path == "/auth/v1/logout":
            return httpx.Response(204)
        if path == "/rest/v1/boards":
            assert request.headers["authorization"].startswith("Bearer access")
            assert request.url.params["user_id"] == "eq.user-1"
            if request.method == "GET":
                return httpx.Response(
                    200, json=[{"version": self.version, "state": self.state}]
                )
            if request.method == "PATCH":
                if self.concurrent_saves:
                    self.concurrent_saves -= 1
                    self.version += 1
                base = int(request.url.params["version"].removeprefix("eq."))
                body = json.loads(request.content)
                if base != self.version:
                    return httpx.Response(200, json=[])
                assert body["version"] == base + 1
                self.version = body["version"]
                self.state = body["state"]
                return httpx.Response(200, json=[{"version": self.version}])
        return httpx.Response(404, json={"message": f"unexpected {path}"})


@pytest.fixture
def supa():
    return FakeSupabase()


@pytest.fixture
def store():
    return MemoryStore()


def _client(supa, store, now=1_000.0):
    return sp.StartpageClient(
        "https://proj.supabase.co/",
        "anon-key",
        store=store,
        http=httpx.Client(transport=httpx.MockTransport(supa)),
        title_fetcher=lambda url: "Moodle",
        clock=lambda: now,
    )


def _signed_in(supa, store, now=1_000.0):
    client = _client(supa, store, now)
    client.verify("me@example.com", "123 456")
    return client


def test_status_and_otp_sign_in(supa, store):
    client = _client(supa, store)
    assert client.status() == {"configured": True, "signedIn": False, "email": None}
    client.send_code("me@example.com", listen=False)
    assert store.get(sp.VERIFIER_VAULT_KEY)
    client.verify("me@example.com", "123 456")
    assert client.status() == {
        "configured": True,
        "signedIn": True,
        "email": "me@example.com",
    }
    session = json.loads(store.get(sp.SESSION_VAULT_KEY))
    assert session["user_id"] == "user-1"
    assert session["expires_at"] == 1_000.0 + 3600


def test_wrong_code_is_a_readable_error(supa, store):
    client = _client(supa, store)
    with pytest.raises(sp.StartpageError, match="expired or is invalid"):
        client.verify("me@example.com", "000000")


def test_pasted_link_is_followed_and_exchanged(supa, store):
    client = _client(supa, store)
    client.send_code("me@example.com", listen=False)
    client.verify("me@example.com", "https://proj.supabase.co/auth/v1/verify-link?t=1")
    assert json.loads(store.get(sp.SESSION_VAULT_KEY))["access_token"] == "access-pkce"
    assert store.get(sp.VERIFIER_VAULT_KEY) is None


def test_link_without_sent_email_asks_for_a_new_one(supa, store):
    client = _client(supa, store)
    with pytest.raises(sp.StartpageError, match="new sign-in email"):
        client.verify("me@example.com", f"{sp.REDIRECT_URL}?code=link-code")


def test_send_code_validates_email(supa, store):
    with pytest.raises(sp.StartpageError):
        _client(supa, store).send_code("not-an-email", listen=False)


def test_expired_session_refreshes(supa, store):
    _signed_in(supa, store, now=1_000.0)
    later = _client(supa, store, now=1_000.0 + 3600)
    assert later.session()["access_token"] == "access-2"


def test_revoked_refresh_signs_out(supa, store):
    _signed_in(supa, store, now=1_000.0)
    supa.refresh_ok = False
    later = _client(supa, store, now=99_999.0)
    with pytest.raises(sp.StartpageError, match="expired"):
        later.session()
    assert store.get(sp.SESSION_VAULT_KEY) is None


def test_add_url_with_hint_saves_next_version(supa, store):
    client = _signed_in(supa, store)
    result = client.add_url("moodle.example", "lectures")
    assert result.added
    assert result.message == 'Added "Moodle" to Lectures on the Uni page.'
    assert supa.version == 8
    uni = supa.state["groups"]["uni"]["bookmarkIds"]
    assert len(uni) == 1
    assert supa.state["bookmarks"][uni[0]]["url"] == "https://moodle.example/"
    assert supa.state["theme"] == {"kept": True}


def test_add_url_without_hint_lists_groups(supa, store):
    client = _signed_in(supa, store)
    result = client.add_url("moodle.example")
    assert result.needs_group and not result.added
    assert "Lectures (Uni page)" in result.message
    assert supa.version == 7


def test_add_url_already_present(supa, store):
    client = _signed_in(supa, store)
    result = client.add_url("https://chat.example", "ai")
    assert result.message == 'That link is already on the start page in "AI" as "Chat".'


def test_add_url_retries_once_when_another_device_saved(supa, store):
    client = _signed_in(supa, store)
    supa.concurrent_saves = 1
    assert client.add_url("moodle.example", "uni").added
    assert supa.version == 9


def test_add_url_gives_up_after_two_clashes(supa, store):
    client = _signed_in(supa, store)
    supa.concurrent_saves = 2
    with pytest.raises(sp.StartpageError, match="kept changing"):
        client.add_url("moodle.example", "uni")


def test_not_signed_in_or_not_configured(supa, store):
    with pytest.raises(sp.StartpageError, match="Not signed in"):
        _client(supa, store).add_url("a.example", "ai")
    blank = sp.StartpageClient("", "", store=store, http=httpx.Client())
    assert blank.status()["configured"] is False
    with pytest.raises(sp.StartpageError, match="not set up"):
        blank.add_url("a.example", "ai")


def test_sign_out_clears_session(supa, store):
    client = _signed_in(supa, store)
    client.sign_out()
    assert store.get(sp.SESSION_VAULT_KEY) is None
    assert any(r.url.path == "/auth/v1/logout" for r in supa.requests)


def test_tool_through_executor(supa, store):
    client = _signed_in(supa, store)
    tool = sp.AddUrlToStartpageTool(client_factory=lambda: client)
    result = ToolExecutor([tool]).execute(
        ToolCall(
            id="1",
            name="add_url_to_startpage",
            arguments='{"url": "moodle.example", "group_hint": "Lectures"}',
        )
    )
    assert result.success, result.content
    assert "Lectures" in result.content


def test_tool_reports_errors_without_raising(supa, store):
    tool = sp.AddUrlToStartpageTool(client_factory=lambda: _client(supa, store))
    assert tool.execute(url="").success is False
    assert tool.execute(url="x.example", group_hint=3).success is False
    not_signed = tool.execute(url="x.example")
    assert not_signed.success is False
    assert "login-startpage" in not_signed.content


def test_project_settings_use_tool_credentials(tmp_path, monkeypatch):
    from openjarvis.core import credentials

    path = tmp_path / "credentials.toml"
    monkeypatch.setattr(credentials, "_default_path", lambda: path)
    monkeypatch.delenv(sp.URL_KEY, raising=False)
    monkeypatch.delenv(sp.ANON_KEY, raising=False)
    with pytest.raises(sp.StartpageError):
        sp.save_project_settings("http://insecure.example", "k")
    sp.save_project_settings("https://proj.supabase.co/", "anon-key")
    assert sp.load_project_settings() == ("https://proj.supabase.co", "anon-key")
    assert "add_url_to_startpage" in path.read_text()


def test_vault_store_round_trip(tmp_path, monkeypatch):
    pytest.importorskip("cryptography")
    from openjarvis.cli import vault_cmd

    monkeypatch.setattr(vault_cmd, "_VAULT_FILE", tmp_path / "vault.enc")
    monkeypatch.setattr(vault_cmd, "_VAULT_KEY_FILE", tmp_path / ".vault_key")
    monkeypatch.setattr(vault_cmd, "DEFAULT_CONFIG_DIR", tmp_path)
    vault = sp.VaultStore()
    vault.set(sp.SESSION_VAULT_KEY, '{"a": 1}')
    assert vault.get(sp.SESSION_VAULT_KEY) == '{"a": 1}'
    assert b"refresh" not in (tmp_path / "vault.enc").read_bytes()
    vault.delete(sp.SESSION_VAULT_KEY)
    assert vault.get(sp.SESSION_VAULT_KEY) is None


def test_canonical_capability():
    assert DEFAULT_TOOL_CAPABILITIES["add_url_to_startpage"] == ["network:fetch"]
