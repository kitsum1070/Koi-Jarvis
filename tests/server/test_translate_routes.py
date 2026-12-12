"""Tests for the translation routes. Google is answered by a mock transport."""

from __future__ import annotations

from urllib.parse import parse_qs

import pytest

fastapi = pytest.importorskip("fastapi")
httpx = pytest.importorskip("httpx")
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from openjarvis.server import translate_routes as tr  # noqa: E402

DICT_REPLY = {
    "sentences": [
        {"trans": "模糊的", "orig": "ambiguous"},
        {"translit": "Móhú de", "src_translit": "amˈbiɡyəwəs"},
    ],
    "dict": [
        {
            "pos": "adjective",
            "terms": ["曖昧", "含糊"],
            "entry": [
                {"word": "曖昧", "reverse_translation": ["ambiguous", "doubtful"]},
                {"word": "含糊", "reverse_translation": ["ambiguous", "vague"]},
            ],
        }
    ],
    "src": "en",
    "definitions": [
        {
            "pos": "adjective",
            "entry": [
                {
                    "gloss": "open to more than one interpretation.",
                    "example": "ambiguous phrases",
                }
            ],
        }
    ],
    "examples": {"example": [{"text": "the question is rather <b>ambiguous</b>"}]},
}


class Google:
    """Records requests and answers them like Google would."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.dict_reply = DICT_REPLY
        self.fail = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail:
            raise httpx.ConnectError("offline", request=request)
        if request.url.path == "/translate_a/single":
            q = request.url.params.get("q")
            if q == "模糊":
                trans = "vague" if request.url.params.get("tl") == "en" else "模糊"
                return httpx.Response(
                    200, json={"sentences": [{"trans": trans}], "src": "zh-CN"}
                )
            return httpx.Response(200, json=self.dict_reply)
        if request.url.path == "/translate_a/t":
            texts = parse_qs(request.content.decode())["q"]
            return httpx.Response(200, json=[[f"[{t}]", "en"] for t in texts])
        return httpx.Response(404)


@pytest.fixture
def google(monkeypatch):
    fake = Google()
    monkeypatch.setattr(tr, "_transport", httpx.MockTransport(fake))
    tr._cache.clear()
    yield fake
    tr._cache.clear()


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(tr.router)
    return TestClient(app)


def test_lookup_returns_dictionary(client, google):
    res = client.post(
        "/v1/translate/lookup", json={"text": " ambiguous ", "target": "zh-HK"}
    )
    assert res.status_code == 200
    body = res.json()
    assert body["translation"] == "模糊的"
    # Pinyin is dropped for Chinese; the English pronunciation stays.
    assert body["translit"] == ""
    assert body["src_translit"] == "amˈbiɡyəwəs"
    assert (
        body["source"] == "en"
        and body["target"] == "zh-HK"
        and body["switched"] is False
    )
    assert body["meanings"][0]["terms"][0] == {
        "word": "曖昧",
        "back": ["ambiguous", "doubtful"],
    }
    assert body["definitions"][0]["entries"][0]["gloss"].startswith("open to")
    assert body["examples"] == ["the question is rather ambiguous"]
    params = google.requests[0].url.params
    assert params.get_list("dt") == ["t", "rm", "bd", "md", "ex"]
    assert params["q"] == "ambiguous"
    # Google has no Hong Kong model; it is asked for Traditional Chinese.
    assert params["tl"] == "zh-TW"


def test_lookup_is_cached(client, google):
    for _ in range(3):
        client.post("/v1/translate/lookup", json={"text": "ambiguous"})
    assert len(google.requests) == 1


def test_sentence_skips_dictionary(client, google):
    client.post("/v1/translate/lookup", json={"text": "It works. Then it stops."})
    assert google.requests[0].url.params.get_list("dt") == ["t", "rm"]


def test_text_in_target_language_goes_to_fallback(client, google):
    body = client.post(
        "/v1/translate/lookup", json={"text": "模糊", "target": "zh-TW"}
    ).json()
    assert body["translation"] == "vague"
    assert body["target"] == "en"
    assert body["switched"] is True


def test_offline_is_502_with_a_readable_message(client, google):
    google.fail = True
    res = client.post("/v1/translate/lookup", json={"text": "ambiguous"})
    assert res.status_code == 502
    assert "internet" in res.json()["detail"]


def test_rejects_non_json_and_bad_language(client, google):
    assert client.post(
        "/v1/translate/lookup", content="text=x", headers={"content-type": "text/plain"}
    ).status_code in (415, 422)
    assert (
        client.post(
            "/v1/translate/lookup", json={"text": "x", "target": "zh-TW&q=1"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/v1/translate/lookup", json={"text": "x" * (tr.MAX_LOOKUP_CHARS + 1)}
        ).status_code
        == 422
    )
    assert google.requests == []


def test_split_markdown_keeps_code_tables_and_markers():
    md = (
        "## Title\n\n- one `x`\n\n```py\nprint('hi')\n```\n\n"
        "| A | B |\n|---|---|\n| c | 1 |"
    )
    parts, segments = tr.split_markdown(md)
    assert [s.source for s in segments] == ["Title", "one `x`", "A", "B", "c"]
    rebuilt = "".join(segments[p].source if isinstance(p, int) else p for p in parts)
    assert rebuilt == md


def test_segment_round_trip_keeps_code_links_and_emphasis():
    seg = tr._Segment("Run `a &amp; b` then [open](http://x/y) **now** & <b>.")
    assert (
        seg.html
        == "Run <code>0</code> then <a i=0>open</a> <b>now</b> &amp; &lt;b&gt;."
    )
    translated = (
        "先執行<code>0</code> ，然後<a i=0>打開</a> <b>現在</b>&amp; &lt;b&gt;。"
    )
    assert (
        seg.restore(translated)
        == "先執行`a &amp; b`，然後[打開](http://x/y) **現在**& <b>。"
    )


def test_text_route_translates_prose_only(client, google):
    md = "Hello **there**\n\n```\ncode line\n```\n- item\n42"
    body = client.post(
        "/v1/translate/text", json={"text": md, "target": "zh-TW"}
    ).json()
    assert body["text"] == "[Hello **there**]\n\n```\ncode line\n```\n- [item]\n42"
    assert body["source"] == "en"
    batch = [r for r in google.requests if r.url.path == "/translate_a/t"]
    assert len(batch) == 1
    assert parse_qs(batch[0].content.decode())["q"] == ["Hello <b>there</b>", "item"]


def test_text_route_retries_empty_segments(client, google, monkeypatch):
    calls = []

    def handler(request):
        texts = parse_qs(request.content.decode())["q"]
        calls.append(texts)
        if len(texts) > 1:
            return httpx.Response(200, json=[["", "en"], ["[b]", "en"]])
        return httpx.Response(200, json=[[f"[{texts[0]}]", "en"]])

    monkeypatch.setattr(tr, "_transport", httpx.MockTransport(handler))
    body = client.post("/v1/translate/text", json={"text": "a\nb"}).json()
    assert body["text"] == "[a]\n[b]"
    assert calls == [["a", "b"], ["a"]]


def test_text_route_without_prose_makes_no_request(client, google):
    body = client.post("/v1/translate/text", json={"text": "```\nx = 1\n```"}).json()
    assert body["text"] == "```\nx = 1\n```"
    assert google.requests == []


def test_family_groups_chinese():
    assert tr.family("zh-TW") == tr.family("yue") == tr.family("zh-CN") == "zh"
    assert tr.family("en-GB") == "en"


def test_bare_web_address_keeps_its_space_before_punctuation():
    seg = tr._Segment("See https://a.example for more")
    assert seg.html == "See <code>0</code> for more"
    assert seg.restore("請參閱<code>0</code> 。") == "請參閱https://a.example 。"


def test_hong_kong_wording_in_lookup(client, google):
    google.dict_reply = {
        "sentences": [{"trans": "軟體"}, {"translit": "Ruǎntǐ"}],
        "dict": [
            {
                "pos": "noun",
                "entry": [
                    {"word": "軟體", "reverse_translation": ["software"]},
                    {"word": "軟件", "reverse_translation": ["software", "program"]},
                ],
            }
        ],
        "src": "en",
    }
    hk = client.post("/v1/translate/lookup", json={"text": "software"}).json()
    assert hk["translation"] == "軟件"
    # Both words become 軟件, listed once.
    assert hk["meanings"][0]["terms"] == [
        {"word": "軟件", "back": ["software", "program"]}
    ]
    assert hk["translit"] == ""
    tw = client.post(
        "/v1/translate/lookup", json={"text": "software", "target": "zh-TW"}
    ).json()
    assert tw["translation"] == "軟體"


def test_chinese_source_has_no_pinyin(client, google):
    google.dict_reply = {
        "sentences": [{"trans": "vague"}, {"src_translit": "Móhú"}],
        "src": "zh-CN",
    }
    body = client.post(
        "/v1/translate/lookup", json={"text": "含糊", "target": "en"}
    ).json()
    assert body["src_translit"] == ""
