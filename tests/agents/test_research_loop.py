"""Tests for the research_loop agent — focused on loop invariants.

The fixtures use a minimal mock engine so these tests are fast and don't
require a running Ollama daemon.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence
from unittest.mock import MagicMock

import pytest

from openjarvis.agents.research_loop import (
    FOLLOW_UP_PROMPT,
    SEARCH_TOOL_SPEC,
    SYSTEM_PROMPT,
    ResearchAgent,
    _hit_url,
    _periods,
    build_sources_for_client,
    renumber_citations,
    shape_earlier_messages,
    shape_results_for_model,
)
from openjarvis.connectors.hybrid_search import SearchHit
from openjarvis.core.run_control import RunControl, RunStopped, use_run
from openjarvis.core.types import Message, Role


class _MockEngine:
    """Engine stub that lets a test script the per-call response.

    ``responses`` is a list of dicts in ``OllamaEngine.generate`` shape
    (``content``, ``tool_calls``, ``usage``); each call to ``generate``
    consumes the next entry. When the script runs out, the engine repeats
    the final entry — handy for "loop forever" mock behaviors.
    """

    def __init__(self, responses: List[Dict[str, Any]]):
        self._responses = list(responses)
        self.calls: List[Dict[str, Any]] = []

    def generate(
        self,
        messages: Sequence,
        *,
        model: str,
        temperature: float = 0.0,
        max_tokens: int = 1024,
        num_ctx: int = 8192,
        tools: Optional[List[Dict[str, Any]]] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        self.calls.append({"tools": tools, "messages": list(messages)})
        if self._responses:
            return (
                self._responses.pop(0)
                if len(self._responses) > 1
                else self._responses[0]
            )
        return {"content": "", "tool_calls": [], "usage": {}}


def _search_call(call_id: str, query: str = "anything") -> Dict[str, Any]:
    return {
        "content": "",
        "tool_calls": [
            {
                "id": call_id,
                "name": "search",
                "arguments": json.dumps({"query": query}),
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


def _text_response(text: str) -> Dict[str, Any]:
    return {
        "content": text,
        "tool_calls": [],
        "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
    }


@pytest.fixture()
def stub_search() -> MagicMock:
    """A HybridSearch stand-in whose .search() returns an empty hit list."""
    s = MagicMock()
    s.search.return_value = []
    return s


def test_forced_synthesis_when_budget_exhausts(stub_search: MagicMock) -> None:
    """Loop exits cleanly with a synthesis even when the model keeps tool-calling.

    With max_iterations=1, the budget is exhausted after a single search.
    The next engine call receives ``tools=None`` and is expected to produce
    a text answer; the new forced-synthesis fallback then makes one more
    no-tools call to ensure we always return something usable.
    """
    # Force the loop to fall through to the new forced-synthesis path: every
    # in-loop iteration returns a tool call (so we never take an early text
    # return), and the final post-loop call returns text.
    engine = _MockEngine(
        responses=[
            _search_call("call-1"),
            _search_call("call-2"),
            _text_response("Here is what I found: nothing usable."),
        ]
    )

    agent = ResearchAgent(engine, stub_search, model="mock", max_iterations=1)
    result = agent.run("test query")

    assert "Here is what I found" in result.answer
    assert "loop exhausted" not in result.answer.lower()
    # The final call was made with tools=None (the forced-synthesis path).
    assert engine.calls[-1]["tools"] is None
    assert all(t.tool_name == "search" for t in result.tool_calls)


def test_forced_synthesis_returns_sentinel_when_model_stays_silent(
    stub_search: MagicMock,
) -> None:
    """If even the forced final call returns no text, surface a clear sentinel.

    This is the gracefully-degraded case: the loop did its best but the model
    refused to emit text. The contract is still that ``answer`` is a non-empty
    string the caller can show to the user.
    """
    engine = _MockEngine(
        responses=[
            _search_call("call-1"),
            _search_call("call-2"),
            {"content": "", "tool_calls": [], "usage": {}},  # silent forced call
        ]
    )

    agent = ResearchAgent(engine, stub_search, model="mock", max_iterations=1)
    result = agent.run("test query")

    assert result.answer  # non-empty
    assert "no synthesis available" in result.answer.lower()


def test_first_turn_text_response_returns_directly(stub_search: MagicMock) -> None:
    """When the model produces text on the very first turn, return it as-is."""
    engine = _MockEngine(responses=[_text_response("Quick answer.")])
    agent = ResearchAgent(engine, stub_search, model="mock", max_iterations=5)
    result = agent.run("hello")
    assert result.answer == "Quick answer."
    assert result.tool_calls == []
    # Only one engine call needed.
    assert len(engine.calls) == 1


def test_clarify_before_any_search_is_rejected(stub_search: MagicMock) -> None:
    """clarify() invoked before a search call must return a runtime error result.

    The system prompt asks the planner to search first, but the loop also
    enforces this at runtime so a non-compliant planner can't surprise the
    user with a pre-emptive clarification.
    """
    clarify_calls: List[str] = []

    def fake_clarify(q: str) -> str:
        clarify_calls.append(q)
        return "user response"

    engine = _MockEngine(
        responses=[
            {
                "content": "",
                "tool_calls": [
                    {
                        "id": "c1",
                        "name": "clarify",
                        "arguments": json.dumps({"question": "who?"}),
                    }
                ],
                "usage": {},
            },
            _text_response("Final."),
        ]
    )

    agent = ResearchAgent(
        engine,
        stub_search,
        model="mock",
        max_iterations=5,
        clarify_handler=fake_clarify,
    )
    result = agent.run("vague query")

    # Handler must not have been called because the dispatch returned an error.
    assert clarify_calls == []
    # No clarify invocation recorded.
    assert all(t.tool_name != "clarify" for t in result.tool_calls)
    assert result.answer == "Final."


# ---------------------------------------------------------------------------
# _hit_url — Slack permalink reconstruction
# ---------------------------------------------------------------------------


def test_hit_url_slack_full_workspace() -> None:
    """A workspace-qualified doc_id produces an ``{team}.slack.com`` permalink."""
    url = _hit_url("slack", "slack:acme:C123:1710500000.000100")
    assert url == "https://acme.slack.com/archives/C123/p1710500000000100"


def test_hit_url_slack_legacy_two_segment_doc_id() -> None:
    """Legacy ``slack:{channel}:{ts}`` ids fall back to the docless form."""
    url = _hit_url("slack", "slack:C123:1710500000.000100")
    assert url == "https://slack.com/archives/C123/p1710500000000100"


def test_hit_url_slack_empty_team_domain() -> None:
    """Empty workspace segment still produces a usable docless permalink."""
    url = _hit_url("slack", "slack::C123:1710500000.000100")
    assert url == "https://slack.com/archives/C123/p1710500000000100"


def test_hit_url_unknown_source_returns_empty() -> None:
    """Unsupported sources don't get a guessed URL."""
    assert _hit_url("notion", "notion:abc") == ""
    assert _hit_url("", "") == ""


def _mk_hit(
    *,
    source: str = "granola",
    document_id: str = "granola:not_abc12345678901",
    url: str = "",
    title: str = "Sprint Planning",
) -> SearchHit:
    """Tiny SearchHit factory for URL-routing tests."""
    return SearchHit(
        chunk_id="c1",
        document_id=document_id,
        chunk_idx=0,
        title=title,
        content_snippet="...",
        source=source,
        timestamp="2024-03-15T10:00:00",
        participants=["alice@co.com"],
        score=0.5,
        bm25_score=0.5,
        vector_score=0.5,
        url=url,
    )


def test_build_sources_prefers_stored_url_over_reconstruction() -> None:
    """When the connector stored a URL, the client gets it verbatim.

    The doc_id-based reconstruction is a *fallback* — sources like Granola
    that supply the URL at ingest time must surface it unchanged.
    """
    stored = "https://notes.granola.ai/d/e98b5d85-ff57-46ac-a0ce-849fc68d086f"
    sources = build_sources_for_client([_mk_hit(url=stored)])
    assert sources[0]["url"] == stored


def test_build_sources_falls_back_to_reconstruction_when_url_missing() -> None:
    """Slack/Gmail still work without a stored URL — reconstructed from doc_id."""
    sources = build_sources_for_client(
        [
            _mk_hit(
                source="slack",
                document_id="slack:acme:C123:1710500000.000100",
                url="",
                title="#general",
            )
        ]
    )
    assert sources[0]["url"] == "https://acme.slack.com/archives/C123/p1710500000000100"


def test_hit_url_granola_not_reconstructible() -> None:
    """Granola doc_ids cannot reconstruct a web URL.

    The Granola web app uses a UUID that is different from the API
    ``note_id`` embedded in our doc_id. Citation URLs for Granola must
    come from the stored ``SearchHit.url`` (populated at ingest time from
    the API's ``web_url`` field). ``_hit_url`` therefore returns empty.
    """
    assert _hit_url("granola", "granola:not_abc12345678901") == ""
    assert _hit_url("granola", "granola:") == ""
    assert _hit_url("granola", "") == ""


# ---------------------------------------------------------------------------
# Sources filter — propagated through _execute_search to HybridSearch.search
# ---------------------------------------------------------------------------


def test_search_with_sources_filter_is_passed_through(
    stub_search: MagicMock,
) -> None:
    """A search tool call carrying ``sources=['granola']`` reaches HybridSearch.

    Without this propagation, "tell me about my Granola notes" returns Gmail
    emails that mention Granola instead of actual meeting notes.
    """
    engine = _MockEngine(
        responses=[
            {
                "content": "",
                "tool_calls": [
                    {
                        "id": "s1",
                        "name": "search",
                        "arguments": json.dumps(
                            {
                                "query": "recent meetings",
                                "sources": ["granola"],
                            }
                        ),
                    }
                ],
                "usage": {},
            },
            _text_response("Here are your recent meetings."),
        ]
    )

    agent = ResearchAgent(engine, stub_search, model="mock", max_iterations=2)
    result = agent.run("tell me about my recent meetings from Granola")

    stub_search.search.assert_called_once()
    kwargs = stub_search.search.call_args.kwargs
    assert kwargs.get("sources") == ["granola"]
    # And the loop terminates with the synthesized answer.
    assert "Here are your recent meetings." in result.answer


def test_search_sources_coerces_scalar_to_list(stub_search: MagicMock) -> None:
    """If the model sends ``sources='slack'`` (string), wrap it as ``['slack']``."""
    engine = _MockEngine(
        responses=[
            {
                "content": "",
                "tool_calls": [
                    {
                        "id": "s1",
                        "name": "search",
                        "arguments": json.dumps(
                            {"query": "anything", "sources": "slack"}
                        ),
                    }
                ],
                "usage": {},
            },
            _text_response("done"),
        ]
    )
    agent = ResearchAgent(engine, stub_search, model="mock", max_iterations=2)
    agent.run("anything in slack")

    kwargs = stub_search.search.call_args.kwargs
    assert kwargs.get("sources") == ["slack"]


# ---------------------------------------------------------------------------
# Prompt + tool schema — the planner must see the sources directive
# ---------------------------------------------------------------------------


def test_tool_schema_sources_lists_known_connectors() -> None:
    """The ``sources`` parameter description enumerates the common connector IDs.

    Without explicit IDs in the description the planner makes up names like
    "Granola" or "Slack workspace" instead of the lowercase connector IDs the
    backend filter actually matches against.
    """
    sources_prop = SEARCH_TOOL_SPEC["function"]["parameters"]["properties"]["sources"]
    desc = sources_prop["description"]
    for connector_id in ("granola", "slack", "gmail", "notion"):
        assert connector_id in desc


def test_system_prompt_mandates_sources_extraction() -> None:
    """The system prompt has a directive telling the planner to extract sources.

    Without it, the model treats "from my Granola notes" as a topical cue
    rather than a hard filter, and returns email about Granola instead of
    Granola records.
    """
    assert "sources=" in SYSTEM_PROMPT
    # Synonym mapping for the most-common alias.
    assert "granola" in SYSTEM_PROMPT.lower()
    assert "meeting notes" in SYSTEM_PROMPT.lower()
    # The dynamic placeholder is what's interpolated per-run.
    assert "{available_sources}" in SYSTEM_PROMPT


def test_system_prompt_routes_upcoming_calendar_as_structured_search() -> None:
    """Upcoming calendar requests need source/time filters, not just keywords."""
    assert 'sources=["gcalendar"]' in SYSTEM_PROMPT
    assert 'time_range={{"start": "{today}"}}' in SYSTEM_PROMPT
    assert 'query=""' in SYSTEM_PROMPT


# ---------------------------------------------------------------------------
# Dynamic available_sources — only list what the user actually has connected
# ---------------------------------------------------------------------------


def test_available_sources_override_appears_in_prompt(
    stub_search: MagicMock,
) -> None:
    """An explicit override is injected into the system prompt verbatim.

    Without this the agent will reference disconnected sources ("I couldn't
    find anything in Notion or Apple Notes") even when those connectors
    have never been wired up.
    """
    engine = _MockEngine(responses=[_text_response("ok")])
    agent = ResearchAgent(
        engine,
        stub_search,
        model="mock",
        max_iterations=1,
        available_sources=["gmail", "slack", "granola"],
    )
    agent.run("hi")
    sys_content = engine.calls[0]["messages"][0].content
    # The connected-sources blurb is interpolated verbatim.
    assert "gmail, slack, granola" in sys_content
    # And the prompt no longer hard-codes a static "Valid IDs include..."
    # enumeration of unconnected sources — those that aren't in the
    # available_sources list shouldn't appear in any *listing*. (Rule 4a
    # still uses Notion as a *narrative example* of how to handle an
    # unconnected source, which is intentional.)
    assert "obsidian" not in sys_content.lower()
    assert "apple_notes" not in sys_content.lower()
    assert "gdrive" not in sys_content.lower()


def test_available_sources_fall_back_to_store(stub_search: MagicMock) -> None:
    """When no override is given, the agent queries the KnowledgeStore.

    Mirrors the live wiring used by the SSE research router: a HybridSearch
    instance that exposes a ``_store`` with ``distinct_sources()``.
    """
    fake_store = MagicMock()
    fake_store.distinct_sources.return_value = ["granola", "slack"]
    stub_search._store = fake_store

    engine = _MockEngine(responses=[_text_response("ok")])
    agent = ResearchAgent(engine, stub_search, model="mock", max_iterations=1)
    agent.run("hi")

    fake_store.distinct_sources.assert_called_once()
    sys_content = engine.calls[0]["messages"][0].content
    assert "granola, slack" in sys_content


def test_available_sources_empty_message_when_nothing_connected(
    stub_search: MagicMock,
) -> None:
    """No connected sources surfaces a clear message instead of a stray {}.

    A missing placeholder would crash `str.format`; a broken format would
    leave a raw ``{available_sources}`` in the prompt. Both are bad UX —
    the test pins the friendly fallback string.
    """
    stub_search._store = None
    engine = _MockEngine(responses=[_text_response("ok")])
    agent = ResearchAgent(
        engine,
        stub_search,
        model="mock",
        max_iterations=1,
        available_sources=[],
    )
    agent.run("hi")
    sys_content = engine.calls[0]["messages"][0].content
    assert "no connected sources" in sys_content
    assert "{available_sources}" not in sys_content


# ---------------------------------------------------------------------------
# Ref offsetting + citation renumbering
# ---------------------------------------------------------------------------


def test_shape_results_for_model_respects_ref_offset() -> None:
    """Multi-search runs hand the model globally unique refs.

    Without offsets, two searches each emit refs 1..20 and the model can't
    disambiguate ``[5]`` across calls — which breaks the renumbering pass
    that runs over the final synthesis.
    """
    hits = [_mk_hit(title=f"t{i}", document_id=f"granola:{i}") for i in range(3)]
    shaped = shape_results_for_model(hits, ref_offset=20)
    refs = [h["ref"] for h in shaped["hits"]]
    assert refs == [21, 22, 23]


def test_build_sources_for_client_respects_ref_offset() -> None:
    """``build_sources_for_client`` agrees with ``shape_results_for_model``."""
    hits = [_mk_hit(title=f"t{i}", document_id=f"granola:{i}") for i in range(3)]
    sources = build_sources_for_client(hits, ref_offset=10)
    assert [s["ref"] for s in sources] == [11, 12, 13]
    # And the connector source is carried so the renumbered final list
    # can show "Granola • Sprint Planning" style chips.
    assert all(s["source"] == "granola" for s in sources)


def test_renumber_citations_first_appearance_order() -> None:
    """Citations are renumbered by first-appearance order in the text."""
    text = "First [7]. Then [3] and again [7]. Finally [12]."
    ref_to_source = {
        3: {"ref": 3, "title": "B"},
        7: {"ref": 7, "title": "A"},
        12: {"ref": 12, "title": "C"},
    }
    new_text, sources = renumber_citations(text, ref_to_source)
    # Order of appearance: 7 → 1, 3 → 2, 12 → 3 (the repeat of 7 keeps its ref).
    assert new_text == "First [1]. Then [2] and again [1]. Finally [3]."
    assert [s["ref"] for s in sources] == [1, 2, 3]
    assert [s["title"] for s in sources] == ["A", "B", "C"]


def test_renumber_citations_drops_uncited_sources() -> None:
    """Sources the synthesis never cited are excluded from the final list.

    The frontend would otherwise show citation chips for hits the model
    silently ignored, which clutters the panel and misleads about what
    the answer actually relied on.
    """
    text = "Only one citation here [5]."
    ref_to_source = {
        1: {"ref": 1, "title": "uncited-A"},
        5: {"ref": 5, "title": "cited"},
        9: {"ref": 9, "title": "uncited-B"},
    }
    new_text, sources = renumber_citations(text, ref_to_source)
    assert new_text == "Only one citation here [1]."
    assert len(sources) == 1
    assert sources[0]["title"] == "cited"


def test_renumber_citations_unknown_ref_left_alone() -> None:
    """A ``[N]`` whose ref isn't in the map is left as-is.

    Defensive: a hallucinated citation shouldn't blow up renumbering or
    silently disappear — the user sees the broken cite and can ask why.
    """
    text = "Real [3], hallucinated [99]."
    ref_to_source = {3: {"ref": 3, "title": "Real"}}
    new_text, sources = renumber_citations(text, ref_to_source)
    assert new_text == "Real [1], hallucinated [99]."
    assert [s["title"] for s in sources] == ["Real"]


# ---------------------------------------------------------------------------
# End-to-end: final_answer event carries renumbered text + sources
# ---------------------------------------------------------------------------


def test_final_answer_event_carries_renumbered_sources(
    stub_search: MagicMock,
) -> None:
    """The ``final_answer`` event includes the deduped, renumbered sources.

    Drives the same renumbering pipeline that's wired into the SSE router's
    ``done`` frame — when this test passes the frontend will receive a
    clean ``[1]..[K]`` numbering aligned with a single sources list.
    """
    # Two hits returned by the search. The synthesis cites the second one
    # twice and the first one once, in the order [2] [1] [2].
    hit_a = _mk_hit(title="A", document_id="granola:a", url="https://a")
    hit_b = _mk_hit(title="B", document_id="granola:b", url="https://b")
    stub_search.search.return_value = [hit_a, hit_b]

    engine = _MockEngine(
        responses=[
            {
                "content": "",
                "tool_calls": [
                    {
                        "id": "s1",
                        "name": "search",
                        "arguments": json.dumps({"query": "topic"}),
                    }
                ],
                "usage": {},
            },
            _text_response("First [2], then [1], then [2] again."),
        ]
    )

    captured: list[dict] = []

    def on_event(ev: dict) -> None:
        captured.append(ev)

    agent = ResearchAgent(
        engine,
        stub_search,
        model="mock",
        max_iterations=2,
        on_event=on_event,
        available_sources=["granola"],
    )
    result = agent.run("anything")

    # The synthesis is renumbered by first appearance: [2]→[1], [1]→[2].
    assert result.answer == "First [1], then [2], then [1] again."

    final = next(ev for ev in captured if ev["type"] == "final_answer")
    assert final["text"] == "First [1], then [2], then [1] again."
    # Two cited sources, in the order they appeared in the synthesis.
    assert [s["ref"] for s in final["sources"]] == [1, 2]
    assert [s["title"] for s in final["sources"]] == ["B", "A"]


def _said(role: Role, text: str) -> Message:
    return Message(role=role, content=text)


def test_a_follow_up_is_written_out_before_the_research(
    stub_search: MagicMock,
) -> None:
    engine = _MockEngine(
        [
            _text_response("What did Anna send last month?"),
            _search_call("Anna"),
            _text_response("done"),
        ]
    )
    history = [
        _said(Role.USER, "What did Anna send last week?"),
        _said(Role.ASSISTANT, "Two emails [1] [2]."),
    ]

    result = ResearchAgent(engine=engine, search=stub_search).run(
        "And last month?", history
    )

    rewrite, research = engine.calls[0], engine.calls[1]
    assert rewrite["messages"][0].content == FOLLOW_UP_PROMPT
    assert rewrite["messages"][1].content == (
        "Earlier messages:\n\nUser: What did Anna send last week?\n\n"
        "Reply: Two emails.\n\nLatest question: And last month?"
    )
    assert not rewrite.get("tools")
    assert research["messages"][1].content == "What did Anna send last month?"
    assert "Two emails" not in str(research["messages"])
    assert result.usage["total_tokens"] == 75


def test_an_empty_rewrite_keeps_the_question(stub_search: MagicMock) -> None:
    engine = _MockEngine([_text_response(" "), _text_response("done")])

    ResearchAgent(engine=engine, search=stub_search).run(
        "And Ben?", [_said(Role.USER, "Mail from Anna?")]
    )

    assert engine.calls[1]["messages"][1].content == "And Ben?"


def test_a_question_without_earlier_messages_is_sent_as_before(
    stub_search: MagicMock,
) -> None:
    engine = _MockEngine([_text_response("done")])

    ResearchAgent(engine=engine, search=stub_search).run("Anything new?")

    _, question = engine.calls[0]["messages"]
    assert len(engine.calls) == 1
    assert question.content == "Anything new?"


def test_earlier_messages_are_few_short_and_without_source_numbers() -> None:
    history = [_said(Role.USER, f"question {n}") for n in range(8)]
    history[3] = _said(Role.USER, "what is items[0] and [1]?")
    history[4] = _said(Role.ASSISTANT, "A [1], b [2, 3] and [4](https://x.example).")
    history[5] = _said(Role.ASSISTANT, "long " * 1000)
    history[6] = _said(Role.ASSISTANT, "[1]")

    shaped = [m.content for m in shape_earlier_messages(history)]

    assert len(shaped) == 5  # six, less the one that was only a source number
    assert shaped[0] == "question 2"
    assert shaped[1] == "what is items[0] and [1]?"
    assert shaped[2] == "A, b and [4](https://x.example)."
    assert len(shaped[3]) <= 1501 and shaped[3].endswith("…")


def test_a_stopped_run_starts_no_further_search_or_model_call(
    stub_search: MagicMock,
) -> None:
    run = RunControl()
    engine = _MockEngine([_search_call("a"), _text_response("never")])
    stub_search.search.side_effect = lambda *args, **kwargs: run.stop() or []

    with use_run(run), pytest.raises(RunStopped):
        ResearchAgent(engine=engine, search=stub_search).run("anything")

    assert stub_search.search.call_count == 1
    assert len(engine.calls) == 1


def test_a_plain_end_date_includes_that_day() -> None:
    parse = ResearchAgent._parse_time_range

    start, end = parse({"start": "2026-11-01", "end": "2026-11-30"})
    assert start.isoformat() == "2026-11-01T00:00:00"
    assert end.isoformat() == "2026-11-30T23:59:59.999999"

    _, exact = parse({"end": "2026-11-30T09:00:00Z"})
    assert exact.isoformat() == "2026-11-30T09:00:00+00:00"


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (
            datetime(2026, 12, 22, 9),
            "Yesterday was 2026-12-21. This week began on 2026-12-21; last week was "
            "2026-12-14 to 2026-12-20. This month began on 2026-12-01; last month was "
            "2026-11-01 to 2026-11-30.",
        ),
        (
            datetime(2027, 1, 1, 9),
            "Yesterday was 2026-12-31. This week began on 2026-12-28; last week was "
            "2026-12-21 to 2026-12-27. This month began on 2027-01-01; last month was "
            "2026-12-01 to 2026-12-31.",
        ),
    ],
)
def test_the_prompt_spells_out_recent_periods(day: datetime, expected: str) -> None:
    assert _periods(day) == expected


@pytest.mark.parametrize(
    ("reply", "researched"),
    [
        ("<think>About Ben.</think>Mail from Ben?", "Mail from Ben?"),
        ("About Ben.</think>\nMail from Ben?", "Mail from Ben?"),
        ("<think>The user asks about Ben, so I", "And Ben?"),
    ],
)
def test_reasoning_never_becomes_the_question(
    stub_search: MagicMock, reply: str, researched: str
) -> None:
    engine = _MockEngine([_text_response(reply), _text_response("done")])

    ResearchAgent(engine=engine, search=stub_search).run(
        "And Ben?", [_said(Role.USER, "Mail from Anna?")]
    )

    assert engine.calls[1]["messages"][1].content == researched


def test_a_rewrite_that_was_cut_off_is_not_used(stub_search: MagicMock) -> None:
    cut_off = _text_response("Mail from Ben about the")
    cut_off["usage"] = {"completion_tokens": 1000}
    engine = _MockEngine([cut_off, _text_response("done")])

    ResearchAgent(engine=engine, search=stub_search).run(
        "And Ben?", [_said(Role.USER, "Mail from Anna?")]
    )

    assert engine.calls[1]["messages"][1].content == "And Ben?"


def test_a_long_question_is_researched_word_for_word(stub_search: MagicMock) -> None:
    engine = _MockEngine([_text_response("done")])
    question = "A pasted email. " * 40 + "Find everything related to this."

    ResearchAgent(engine=engine, search=stub_search).run(
        question, [_said(Role.USER, "Mail from Anna?")]
    )

    assert len(engine.calls) == 1
    assert engine.calls[0]["messages"][1].content == question


def test_earlier_replies_keep_the_answer_and_not_the_reasoning() -> None:
    history = [
        _said(Role.ASSISTANT, "<think>" + "hmm " * 1000 + "</think>Casa Azul [1]."),
        _said(Role.ASSISTANT, "Half an answer <think>and then"),
        _said(Role.ASSISTANT, "x" + " " * 200_000 + "end"),
    ]

    assert [m.content for m in shape_earlier_messages(history)] == [
        "Casa Azul.",
        "Half an answer",
        "x",
    ]


def test_an_empty_filtered_search_names_its_filters(stub_search: MagicMock) -> None:
    filtered = _search_call("hotel")
    filtered["tool_calls"][0]["arguments"] = json.dumps(
        {"query": "hotel", "time_range": {"start": "2026-12-22"}, "sources": ["gmail"]}
    )
    engine = _MockEngine([filtered, _search_call("hotel"), _text_response("none")])

    ResearchAgent(engine=engine, search=stub_search).run("Which hotel?")

    results = [
        json.loads(m.content)
        for m in engine.calls[-1]["messages"]
        if m.role == Role.TOOL
    ]
    assert "these filters: time_range, sources." in results[0]["hint"]
    assert "hint" not in results[1]
