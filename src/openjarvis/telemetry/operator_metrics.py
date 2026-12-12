"""SQLite storage for per-operator run records and custom metric counters.

Lives in the same database file as :class:`~openjarvis.telemetry.store.
TelemetryStore` (``[telemetry] db_path``) but uses its own tables and its own
connection, so it never contends with the batched inference writer.  Operator
ticks are low-volume (one row per tick), so rows are written immediately:
the run history also backs the per-operator sliding-window rate limits and
must be visible to the next tick straight away.
"""

from __future__ import annotations

import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

_CREATE_RUNS = """\
CREATE TABLE IF NOT EXISTS operator_runs (
    run_id            TEXT PRIMARY KEY,
    operator_id       TEXT    NOT NULL,
    started_at        REAL    NOT NULL,
    ended_at          REAL,
    status            TEXT    NOT NULL DEFAULT 'running',
    success           INTEGER NOT NULL DEFAULT 0,
    duration_seconds  REAL    NOT NULL DEFAULT 0.0,
    inference_calls   INTEGER NOT NULL DEFAULT 0,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens      INTEGER NOT NULL DEFAULT 0,
    energy_joules     REAL    NOT NULL DEFAULT 0.0,
    cost_usd          REAL    NOT NULL DEFAULT 0.0,
    inference_latency_seconds REAL NOT NULL DEFAULT 0.0,
    trigger           TEXT    NOT NULL DEFAULT '',
    error             TEXT    NOT NULL DEFAULT ''
);
"""

_CREATE_RUNS_INDEX = """\
CREATE INDEX IF NOT EXISTS idx_operator_runs_op_started
ON operator_runs (operator_id, started_at);
"""

_CREATE_CUSTOM = """\
CREATE TABLE IF NOT EXISTS operator_custom_metrics (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    operator_id TEXT    NOT NULL,
    run_id      TEXT    NOT NULL DEFAULT '',
    name        TEXT    NOT NULL,
    value       REAL    NOT NULL DEFAULT 0.0,
    recorded_at REAL    NOT NULL
);
"""

_CREATE_CUSTOM_INDEX = """\
CREATE INDEX IF NOT EXISTS idx_operator_custom_metrics_op
ON operator_custom_metrics (operator_id, recorded_at);
"""

# Columns added after the first release of each table.  Same idempotent
# ALTER TABLE pattern as ``TelemetryStore._migrate_schema``.
_MIGRATE_RUN_COLUMNS: List[tuple[str, str]] = [
    ("inference_latency_seconds", "REAL NOT NULL DEFAULT 0.0"),
    ("trigger", "TEXT NOT NULL DEFAULT ''"),
]

# Statuses of runs that actually started an agent (count towards run limits).
EXECUTED_STATUSES = ("running", "success", "error", "inference_limited")


class OperatorMetricsStore:
    """Append-mostly store for operator run rows and custom counters."""

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = str(db_path)
        if self._db_path != ":memory:":
            from openjarvis.security.file_utils import secure_create

            secure_create(Path(self._db_path))
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._lock = threading.Lock()
        self._closed = False
        if self._db_path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._conn.execute(_CREATE_RUNS)
        self._conn.execute(_CREATE_RUNS_INDEX)
        self._conn.execute(_CREATE_CUSTOM)
        self._conn.execute(_CREATE_CUSTOM_INDEX)
        self._conn.commit()
        self._migrate_schema()

    @property
    def db_path(self) -> str:
        return self._db_path

    def _migrate_schema(self) -> None:
        for col_name, col_def in _MIGRATE_RUN_COLUMNS:
            try:
                self._conn.execute(
                    f"ALTER TABLE operator_runs ADD COLUMN {col_name} {col_def}"
                )
            except sqlite3.OperationalError:
                pass  # Column already exists
        self._conn.commit()

    # -- writes --------------------------------------------------------------

    def start_run(
        self,
        operator_id: str,
        *,
        started_at: Optional[float] = None,
        trigger: str = "",
        status: str = "running",
    ) -> str:
        """Insert a run row and return its ``run_id``."""
        run_id = uuid.uuid4().hex
        ts = time.time() if started_at is None else started_at
        with self._lock:
            self._ensure_open()
            self._conn.execute(
                "INSERT INTO operator_runs (run_id, operator_id, started_at, "
                "status, trigger) VALUES (?, ?, ?, ?, ?)",
                (run_id, operator_id, ts, status, trigger),
            )
            self._conn.commit()
        return run_id

    def finish_run(
        self,
        run_id: str,
        *,
        status: str,
        success: bool,
        ended_at: Optional[float] = None,
        inference_calls: int = 0,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        energy_joules: float = 0.0,
        cost_usd: float = 0.0,
        inference_latency_seconds: float = 0.0,
        error: str = "",
    ) -> None:
        """Complete a run row created by :meth:`start_run`."""
        ts = time.time() if ended_at is None else ended_at
        with self._lock:
            self._ensure_open()
            row = self._conn.execute(
                "SELECT started_at FROM operator_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            started = row[0] if row else ts
            self._conn.execute(
                "UPDATE operator_runs SET ended_at = ?, status = ?, success = ?, "
                "duration_seconds = ?, inference_calls = ?, prompt_tokens = ?, "
                "completion_tokens = ?, total_tokens = ?, energy_joules = ?, "
                "cost_usd = ?, inference_latency_seconds = ?, error = ? "
                "WHERE run_id = ?",
                (
                    ts,
                    status,
                    1 if success else 0,
                    max(0.0, ts - started),
                    int(inference_calls),
                    int(prompt_tokens),
                    int(completion_tokens),
                    int(total_tokens or (prompt_tokens + completion_tokens)),
                    float(energy_joules),
                    float(cost_usd),
                    float(inference_latency_seconds),
                    error[:2000],
                    run_id,
                ),
            )
            self._conn.commit()

    def record_skipped_run(
        self, operator_id: str, *, status: str, error: str, trigger: str = ""
    ) -> str:
        """Record a run that was not executed (for example ``rate_limited``)."""
        now = time.time()
        run_id = self.start_run(
            operator_id, started_at=now, trigger=trigger, status=status
        )
        self.finish_run(run_id, status=status, success=False, ended_at=now, error=error)
        return run_id

    def record_custom_metric(
        self,
        operator_id: str,
        name: str,
        value: float,
        *,
        run_id: str = "",
        recorded_at: Optional[float] = None,
    ) -> None:
        ts = time.time() if recorded_at is None else recorded_at
        with self._lock:
            self._ensure_open()
            self._conn.execute(
                "INSERT INTO operator_custom_metrics "
                "(operator_id, run_id, name, value, recorded_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (operator_id, run_id, name, float(value), ts),
            )
            self._conn.commit()

    # -- reads ---------------------------------------------------------------

    def count_runs_since(self, operator_id: str, since: float) -> int:
        """Count executed (not skipped) runs started at or after *since*."""
        placeholders = ",".join("?" for _ in EXECUTED_STATUSES)
        with self._lock:
            self._ensure_open()
            row = self._conn.execute(
                "SELECT COUNT(*) FROM operator_runs WHERE operator_id = ? "
                f"AND started_at >= ? AND status IN ({placeholders})",
                (operator_id, since, *EXECUTED_STATUSES),
            ).fetchone()
        return int(row[0] or 0)

    def inference_calls_since(
        self, operator_id: str, since: float, *, exclude_run_id: str = ""
    ) -> int:
        """Sum inference calls of runs started at or after *since*."""
        with self._lock:
            self._ensure_open()
            row = self._conn.execute(
                "SELECT COALESCE(SUM(inference_calls), 0) FROM operator_runs "
                "WHERE operator_id = ? AND started_at >= ? AND run_id != ?",
                (operator_id, since, exclude_run_id),
            ).fetchone()
        return int(row[0] or 0)

    def run_stats(
        self,
        operator_id: str,
        *,
        since: Optional[float] = None,
        until: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Aggregate built-in statistics for one operator over a window."""
        where, params = self._window("operator_id = ?", [operator_id], since, until)
        with self._lock:
            self._ensure_open()
            row = self._conn.execute(
                "SELECT "
                "COALESCE(SUM(CASE WHEN status NOT IN ('rate_limited') "
                "THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN status IN ('error', 'inference_limited', "
                "'denied') THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN status = 'rate_limited' "
                "THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN status = 'inference_limited' "
                "THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN status != 'rate_limited' "
                "THEN duration_seconds ELSE 0 END), 0.0), "
                "COALESCE(SUM(inference_calls), 0), "
                "COALESCE(SUM(prompt_tokens), 0), "
                "COALESCE(SUM(completion_tokens), 0), "
                "COALESCE(SUM(total_tokens), 0), "
                "COALESCE(SUM(energy_joules), 0.0), "
                "COALESCE(SUM(cost_usd), 0.0), "
                "COALESCE(SUM(inference_latency_seconds), 0.0) "
                f"FROM operator_runs WHERE {where}",
                params,
            ).fetchone()
            last = self._conn.execute(
                "SELECT started_at, ended_at, status, error FROM operator_runs "
                f"WHERE {where} ORDER BY started_at DESC LIMIT 1",
                params,
            ).fetchone()
        (
            runs,
            successes,
            failures,
            rate_limited,
            inference_limited,
            total_duration,
            inference_calls,
            prompt_tokens,
            completion_tokens,
            total_tokens,
            energy,
            cost,
            inference_latency,
        ) = row
        completed = successes + failures
        return {
            "runs": int(runs),
            "successes": int(successes),
            "failures": int(failures),
            "rate_limited": int(rate_limited),
            "inference_limited": int(inference_limited),
            "success_rate": (successes / completed) if completed else 0.0,
            "total_duration_seconds": float(total_duration),
            "avg_duration_seconds": (
                float(total_duration) / completed if completed else 0.0
            ),
            "inference_calls": int(inference_calls),
            "prompt_tokens": int(prompt_tokens),
            "completion_tokens": int(completion_tokens),
            "total_tokens": int(total_tokens),
            "energy_joules": float(energy),
            "cost_usd": float(cost),
            "inference_latency_seconds": float(inference_latency),
            "last_run_at": float(last[0]) if last else None,
            "last_status": last[2] if last else None,
            "last_error": (last[3] or None) if last else None,
        }

    def custom_metric_totals(
        self,
        operator_id: str,
        *,
        since: Optional[float] = None,
        until: Optional[float] = None,
    ) -> Dict[str, float]:
        """Sum custom metric values per name over a window."""
        where, params = self._window(
            "operator_id = ?", [operator_id], since, until, column="recorded_at"
        )
        with self._lock:
            self._ensure_open()
            rows = self._conn.execute(
                "SELECT name, SUM(value) FROM operator_custom_metrics "
                f"WHERE {where} GROUP BY name",
                params,
            ).fetchall()
        return {name: float(total) for name, total in rows}

    def recent_runs(self, operator_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        with self._lock:
            self._ensure_open()
            cur = self._conn.execute(
                "SELECT * FROM operator_runs WHERE operator_id = ? "
                "ORDER BY started_at DESC LIMIT ?",
                (operator_id, limit),
            )
            columns = [desc[0] for desc in cur.description]
            return [dict(zip(columns, r)) for r in cur.fetchall()]

    # -- helpers -------------------------------------------------------------

    @staticmethod
    def _window(
        base: str,
        params: List[Any],
        since: Optional[float],
        until: Optional[float],
        *,
        column: str = "started_at",
    ) -> tuple[str, tuple[Any, ...]]:
        clauses = [base]
        values = list(params)
        if since is not None:
            clauses.append(f"{column} >= ?")
            values.append(since)
        if until is not None:
            clauses.append(f"{column} <= ?")
            values.append(until)
        return " AND ".join(clauses), tuple(values)

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("OperatorMetricsStore is closed")

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._conn.close()
            self._closed = True


__all__ = ["EXECUTED_STATUSES", "OperatorMetricsStore"]
