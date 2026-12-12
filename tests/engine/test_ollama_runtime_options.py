"""Tests for Ollama runtime option wiring (num_ctx / num_gpu)."""

from __future__ import annotations

from openjarvis.engine.ollama import _ollama_request_options


def test_with_explicit_runtime_kwargs() -> None:
    opts = _ollama_request_options(
        temperature=0.5,
        max_tokens=512,
        kwargs={"num_ctx": 64000, "num_gpu": 12},
    )
    assert opts["num_ctx"] == 64000
    assert opts["num_gpu"] == 12


def test_default_num_ctx_when_omitted(monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setenv("JARVIS_NUM_CTX", "24576")
    opts = _ollama_request_options(
        temperature=0.7,
        max_tokens=1024,
        kwargs={},
    )
    assert opts["num_ctx"] == 24576
    assert "num_gpu" not in opts


def test_keep_alive_values() -> None:
    from openjarvis.engine.ollama import _keep_alive_value

    assert _keep_alive_value(None) is None
    assert _keep_alive_value("") is None
    assert _keep_alive_value("  ") is None
    # A bare number in a string would be rejected by Ollama as a duration
    # without a unit, so it is sent as a number.
    assert _keep_alive_value("-1") == -1
    assert _keep_alive_value(-1) == -1
    assert _keep_alive_value(0) == 0
    assert _keep_alive_value("30m") == "30m"
