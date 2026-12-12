# Operators

Operators are persistent agents that run on a schedule. Each one is described by a TOML manifest: what it does, which tools it may use, how often it runs and what it reports. OpenJarvis ships four operators (`researcher`, `news_digest`, `knowledge_curator` and `system_monitor`) in `src/openjarvis/operators/data/`, and discovers your own manifests in `~/.openjarvis/operators/`.

Every tick, scheduled or started by hand, runs the `operative` agent with the manifest's system prompt and tools. OpenJarvis records metrics for each tick, restricts its tool calls to the capabilities the manifest declares and applies per-operator rate limits.

---

## Commands

| Command | What it does |
|---------|--------------|
| `jarvis operators list` | List discovered manifests |
| `jarvis operators info <id>` | Show a manifest, including capabilities and limits |
| `jarvis operators activate <id>` | Schedule the operator (refused if its tools need undeclared capabilities) |
| `jarvis operators deactivate <id>` | Cancel the scheduled task |
| `jarvis operators pause <id>` / `resume <id>` | Pause or resume the scheduled task |
| `jarvis operators run <id>` | Run one tick now, with the same checks and limits as a scheduled tick |
| `jarvis operators status [--since 24h]` | State of every operator with a compact metrics summary |
| `jarvis operators metrics <id> [--since 7d] [--json]` | Full metrics for one operator, including custom counters |
| `jarvis operators logs <id>` | Scheduler log for the operator's task |
| `jarvis operators install <file.toml>` | Copy a manifest into `~/.openjarvis/operators/` |

`--since` accepts `30m`, `24h`, `7d`, `2w`, `all` or an ISO date such as `2026-11-01`.

---

## Running operators on a schedule

Activating an operator stores its task in the scheduler database; the ticks themselves run only while a scheduler process is up. Either enable the scheduler in `jarvis serve`:

```toml
[scheduler]
enabled = true

[operators]
# Activated (or refreshed from the manifest) every time the scheduler starts.
auto_activate = ["news_digest", "system_monitor"]
```

or keep `jarvis scheduler start` running in a terminal. Both can run at the same time; only one executes ticks. See [Scheduler](scheduler.md) for details.

Activation persists across restarts, so `auto_activate` is optional: it saves running `jarvis operators activate` by hand and picks up manifest changes on every start. A tick missed while the machine was off runs once when the scheduler starts again.

Cron schedules are evaluated in a time zone, not in UTC. A manifest can set its own:

```toml
[operator.schedule]
type = "cron"
value = "0 9 * * *"
timezone = "Europe/London"
```

Without one, the operator uses `[operators] timezone`, and if that is empty, this machine's local time zone. `jarvis operators activate` prints the zone it used. Reactivate an operator after changing its time zone.

---

## Manifest reference

```toml
[operator]
id = "news_digest"
name = "News Digest Operator"
description = "Daily news digest with deduplication and summary generation."
metrics = ["articles_processed", "digests_generated"]
required_capabilities = ["network:fetch", "memory:read", "memory:write"]

[operator.schedule]
type = "cron"          # cron | interval | once
value = "0 8 * * *"

[operator.limits]
max_runs_per_hour = 4
max_inference_calls_per_hour = 100
max_inference_calls_per_run = 30

[operator.agent]
tools = ["web_search", "memory_store", "memory_retrieve", "think", "record_metric"]
max_turns = 15
temperature = 0.3
system_prompt = """
...
Before finishing, call record_metric with name "articles_processed" and the
number of articles you reviewed this tick.
"""
```

`max_turns` and `temperature` apply to scheduled ticks as well as `jarvis operators run`.

---

## Metrics

Each tick writes one row to the `operator_runs` table in the telemetry database (`[telemetry] db_path`, by default `~/.openjarvis/telemetry.db`). A row holds the operator ID, start and end time, status, duration, number of inference calls, prompt and completion tokens, energy in joules, cost (when the engine reports one) and any error. When telemetry is disabled, rows are kept in memory for the lifetime of the process, so rate limits still work.

A tick ends with one of these statuses:

| Status | Meaning |
|--------|---------|
| `success` | The agent finished normally |
| `error` | The agent or engine raised an error |
| `inference_limited` | The run used up its inference budget and was stopped |
| `rate_limited` | The tick was skipped because a limit was already reached |
| `denied` | The tick was refused because its tools need undeclared capabilities |

### Built-in metrics

These are always available for every operator: `runs`, `successes`, `failures`, `rate_limited`, `inference_limited`, `success_rate`, `total_duration_seconds`, `avg_duration_seconds`, `inference_calls`, `prompt_tokens`, `completion_tokens`, `total_tokens`, `energy_joules`, `cost_usd`, `inference_latency_seconds`, `last_run_at`, `last_status` and `last_error`.

The older summary names `total_calls`, `total_cost`, `total_energy_joules` and `total_latency` are still accepted in `metrics` and return the same figures for this operator only.

### Custom metrics

Any other name in `metrics` is a custom counter. The operator reports it by calling the built-in `record_metric` tool during a tick:

```json
{"name": "articles_processed", "value": 12}
```

`value` defaults to 1 and is added to a running total. The tool only accepts names declared in the manifest, needs no capabilities and does nothing outside an operator run. Add `record_metric` to the manifest's `tools` and tell the agent in the system prompt when to call it.

### Reading metrics from Python

```python
import time

from openjarvis.operators import OperatorManager

manager = OperatorManager(system)
manager.discover("~/.openjarvis/operators")
stats = manager.collect_metrics("news_digest", since=time.time() - 86400)
stats["successes"], stats["total_tokens"], stats["custom"]["articles_processed"]
```

---

## Capabilities

`required_capabilities` is an allow-list of capability patterns for the operator's tool calls. Patterns use shell-style wildcards, so `memory:*` covers `memory:read` and `memory:write`. The capability names are the ones used by the [security policy](security.md): `file:read`, `file:write`, `network:fetch`, `code:execute`, `memory:read`, `memory:write`, `channel:send`, `tool:invoke`, `schedule:create` and `system:admin`.

When the list is not empty:

- **Activation is checked.** `activate` and `run` refuse an operator whose tools need a capability outside the list, and the error names each tool and the capability it is missing, for example `web_search needs network:fetch`.
- **Every tool call is checked.** During a tick, a call that needs a capability outside the list is denied, logged and written to the security audit log with the operator ID.
- **The global policy still applies.** An explicit denial in the capability policy file still wins. Policy entries for the agent ID `operator:<id>` apply to that operator only, so you can restrict one operator further without touching the others.

When the list is empty, the operator keeps the behaviour of earlier versions: its tool calls are limited only by the global policy. OpenJarvis logs a warning when such an operator is registered.

---

## Rate limits

Limits use a sliding one-hour window over the operator's run history, so they also hold across restarts when telemetry is stored on disk. `0` means unlimited.

| Key | Default | Effect when reached |
|-----|---------|---------------------|
| `max_runs_per_hour` | 60 | Further ticks are skipped and recorded as `rate_limited` |
| `max_inference_calls_per_hour` | 600 | The running tick is stopped (`inference_limited`); later ticks are skipped until the window frees up |
| `max_inference_calls_per_run` | 0 | The running tick is stopped (`inference_limited`) |

The defaults never trip for the shipped operators: the busiest one runs every five minutes with at most ten turns per tick. Values in a manifest's `[operator.limits]` table override the defaults for that operator. To change the defaults for every operator, set them in `config.toml`:

```toml
[operators]
max_runs_per_hour = 30
max_inference_calls_per_hour = 300
max_inference_calls_per_run = 40
```

Skipped and stopped ticks never raise errors in the scheduler: the scheduler logs the reason, records the run and moves on to the next scheduled time. Each one also publishes an `operator_rate_limited` event on the event bus, alongside the `operator_tick_start` and `operator_tick_end` events published for every tick.
