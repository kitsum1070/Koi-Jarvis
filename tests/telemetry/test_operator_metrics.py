"""Tests for the per-operator run store in the telemetry database."""

from __future__ import annotations

import sqlite3
import time

from openjarvis.telemetry.operator_metrics import OperatorMetricsStore
from openjarvis.telemetry.store import TelemetryStore


def test_shares_database_with_telemetry_store(tmp_path):
    db = tmp_path / "telemetry.db"
    telemetry = TelemetryStore(db, flush_interval_seconds=0)
    store = OperatorMetricsStore(db)
    run_id = store.start_run("op", trigger="schedule")
    store.finish_run(run_id, status="success", success=True, inference_calls=2)
    store.close()
    telemetry.close()

    conn = sqlite3.connect(db)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    conn.close()
    assert {"telemetry", "operator_runs", "operator_custom_metrics"} <= tables


def test_reopen_is_idempotent_and_persists(tmp_path):
    db = tmp_path / "telemetry.db"
    store = OperatorMetricsStore(db)
    run_id = store.start_run("op")
    store.finish_run(run_id, status="success", success=True, inference_calls=3)
    store.record_custom_metric("op", "items", 2, run_id=run_id)
    store.close()

    reopened = OperatorMetricsStore(db)
    assert reopened.count_runs_since("op", time.time() - 60) == 1
    assert reopened.inference_calls_since("op", time.time() - 60) == 3
    assert reopened.custom_metric_totals("op") == {"items": 2.0}
    reopened.close()


def test_migrates_older_table(tmp_path):
    db = tmp_path / "telemetry.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE operator_runs (run_id TEXT PRIMARY KEY, operator_id TEXT "
        "NOT NULL, started_at REAL NOT NULL, ended_at REAL, status TEXT NOT NULL "
        "DEFAULT 'running', success INTEGER NOT NULL DEFAULT 0, duration_seconds "
        "REAL NOT NULL DEFAULT 0.0, inference_calls INTEGER NOT NULL DEFAULT 0, "
        "prompt_tokens INTEGER NOT NULL DEFAULT 0, completion_tokens INTEGER NOT "
        "NULL DEFAULT 0, total_tokens INTEGER NOT NULL DEFAULT 0, energy_joules "
        "REAL NOT NULL DEFAULT 0.0, cost_usd REAL NOT NULL DEFAULT 0.0, error "
        "TEXT NOT NULL DEFAULT '')"
    )
    conn.commit()
    conn.close()

    store = OperatorMetricsStore(db)
    run_id = store.start_run("op", trigger="manual")
    store.finish_run(
        run_id, status="success", success=True, inference_latency_seconds=1.5
    )
    stats = store.run_stats("op")
    assert stats["inference_latency_seconds"] == 1.5
    store.close()


def test_run_stats_aggregation():
    store = OperatorMetricsStore(":memory:")
    now = time.time()
    first = store.start_run("op", started_at=now - 30)
    store.finish_run(
        first,
        status="success",
        success=True,
        ended_at=now - 20,
        inference_calls=2,
        prompt_tokens=100,
        completion_tokens=40,
        energy_joules=5.0,
        cost_usd=0.01,
    )
    second = store.start_run("op", started_at=now - 10)
    store.finish_run(
        second,
        status="inference_limited",
        success=False,
        ended_at=now - 6,
        inference_calls=3,
        error="limit",
    )
    store.record_skipped_run("op", status="rate_limited", error="too many")

    stats = store.run_stats("op")
    assert stats["runs"] == 2
    assert stats["successes"] == 1
    assert stats["failures"] == 1
    assert stats["inference_limited"] == 1
    assert stats["rate_limited"] == 1
    assert stats["success_rate"] == 0.5
    assert stats["total_duration_seconds"] == 14.0
    assert stats["avg_duration_seconds"] == 7.0
    assert stats["inference_calls"] == 5
    assert stats["total_tokens"] == 140
    assert stats["energy_joules"] == 5.0
    assert stats["last_status"] == "rate_limited"
    # Skipped runs do not count towards the run limit window.
    assert store.count_runs_since("op", now - 60) == 2


def test_custom_metric_window():
    store = OperatorMetricsStore(":memory:")
    now = time.time()
    store.record_custom_metric("op", "a", 1, recorded_at=now - 100)
    store.record_custom_metric("op", "a", 2, recorded_at=now)
    store.record_custom_metric("other", "a", 5, recorded_at=now)
    assert store.custom_metric_totals("op") == {"a": 3.0}
    assert store.custom_metric_totals("op", since=now - 10) == {"a": 2.0}
