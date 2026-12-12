"""Tests for the ``jarvis operators status`` and ``metrics`` commands."""

from __future__ import annotations

import json
import time

import click
import pytest
from click.testing import CliRunner

from openjarvis.cli import operators_cmd
from openjarvis.cli.operators_cmd import _parse_since, operators
from openjarvis.core.config import JarvisConfig
from openjarvis.telemetry.operator_metrics import OperatorMetricsStore


@pytest.fixture
def telemetry_db(tmp_path, monkeypatch):
    config = JarvisConfig()
    config.telemetry.db_path = str(tmp_path / "telemetry.db")
    config.scheduler.db_path = str(tmp_path / "scheduler.db")
    config.operators.manifests_dir = str(tmp_path / "operators")
    monkeypatch.setattr("openjarvis.core.config.load_config", lambda *a, **k: config)
    # Wide enough that rich does not wrap table cells.
    monkeypatch.setenv("COLUMNS", "200")
    return config.telemetry.db_path


def test_parse_since():
    now = time.time()
    assert _parse_since("all") is None
    assert abs(_parse_since("7d") - (now - 7 * 86400)) < 5
    assert abs(_parse_since("30m") - (now - 1800)) < 5
    assert _parse_since("2026-01-01") is not None
    with pytest.raises(click.BadParameter):
        _parse_since("soon")


def test_metrics_json(telemetry_db):
    store = OperatorMetricsStore(telemetry_db)
    run_id = store.start_run("researcher")
    store.finish_run(
        run_id,
        status="success",
        success=True,
        inference_calls=4,
        prompt_tokens=100,
        completion_tokens=20,
    )
    store.record_custom_metric("researcher", "articles_found", 3, run_id=run_id)
    store.record_custom_metric("researcher", "not_declared", 9, run_id=run_id)
    store.close()

    result = CliRunner().invoke(operators, ["metrics", "researcher", "--json"])

    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data["runs"] == 1
    assert data["inference_calls"] == 4
    assert data["total_tokens"] == 120
    assert data["custom"] == {"articles_found": 3.0, "summaries_generated": 0.0}


def test_metrics_table_and_status(telemetry_db):
    store = OperatorMetricsStore(telemetry_db)
    store.record_skipped_run("system_monitor", status="rate_limited", error="busy")
    store.close()

    runner = CliRunner()
    table = runner.invoke(operators, ["metrics", "system_monitor", "--since", "1h"])
    assert table.exit_code == 0
    assert "Skipped (rate limited)" in table.output
    assert "checks_run" in table.output

    status = runner.invoke(operators, ["status"])
    assert status.exit_code == 0
    assert "system_monitor" in status.output
    assert "0/0/1" in status.output


def test_metrics_unknown_operator(telemetry_db):
    result = CliRunner().invoke(operators, ["metrics", "nope"])
    assert "Operator not found: nope" in result.output


def test_builtin_dir_is_scanned():
    assert (operators_cmd._builtin_operators_dir() / "researcher.toml").exists()
