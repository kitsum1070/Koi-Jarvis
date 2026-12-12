# Usage analytics

Koi-Jarvis sends no usage analytics. The analytics client inherited from
OpenJarvis is still in the code, but it has no default destination: nothing
leaves your machine unless you point it at a PostHog project you run and turn
it on. This page describes what it would send and how to configure it.

## Turning it on

Set all three values in the `[analytics]` section of `config.toml`:

```toml
[analytics]
enabled = true
host = "https://your-posthog.example.org"
key = "phc_..."
```

With `enabled = true` but no `host` or `key`, nothing is sent. Restart the
server after changing these settings. To stop sending:

```bash
jarvis config set analytics.enabled false
```

Each install gets one random ID, stored in `~/.openjarvis/anon_id`, which links
its events together. Chat content is never sent, only counts, timings and
feature names.

## What it sends

### Lifecycle events

| Event | Source | Why we send it |
|---|---|---|
| `install_started` | `install.sh` | Top of install funnel |
| `install_stage_completed` | `install.sh` | Per-stage timing: where do people drop off? |
| `install_completed` | `install.sh` | Did the install succeed? |
| `install_failed` | `install.sh` | Which stage failed, and on what OS |
| `app_opened` | Backend | DAU / WAU / MAU |
| `first_chat_sent` | Backend | First-ever message (activation) |
| `uninstall_started` | `uninstall.sh` (if user runs it) | Churn signal |

### Usage events

| Event | Why we send it |
|---|---|
| `chat_session_ended` | Aggregated per-session: turn count, tokens, latency, tool count |
| `tool_first_used` | Which built-in tools are actually adopted |
| `model_changed` | How often users switch models |
| `feature_used` | Which features get traffic, which don't |
| `connector_auth_completed` | Which connectors people set up |
| `error_shown_to_user` | User-visible error class (not stack trace) |
| `feedback_submitted` | Was a rating given? Was a comment included? |
| `settings_changed` | Which settings get toggled |
| `usage_daily_summary` | Once-per-day aggregated counts |

The canonical, authoritative list with every property name and its
type validator lives in
[`src/openjarvis/analytics/events.py`](../src/openjarvis/analytics/events.py).
That file is the only place new events can be added; PR review is
the gate.

## Backend safeguards

Backend events use a property allowlist and value-level redaction:

- **Chat content**: prompts, model outputs, system messages, tool args.
- **File paths**: anything matching `~/`, `$HOME`, `/Users/<name>`, `/home/<name>`, `file://`.
- **Emails** matching the redaction patterns.
- **IP addresses** (IPv4 + IPv6) in property values. IP geolocation is
  disabled in the backend SDK; the receiving infrastructure can still
  observe connection IPs.
- **MAC addresses** matching the redaction patterns. Event properties do
  not include hardware serials or drive UUIDs.
- **Stack traces**: only error class enums.
- **API keys, OAuth tokens, JWTs, bearer tokens, password assignments**:
  matched and dropped at value level.
- **Hostnames** that look personal (e.g. `alice-macbook.local`).
- **Lists, dicts, sets**: composite values are never sent so PII can't
  smuggle through inside containers.

Two independent filters run before backend event properties are sent:

1. [`src/openjarvis/analytics/redaction.py`](../src/openjarvis/analytics/redaction.py): value-level pattern matching (20+ regexes for PII).
2. [`src/openjarvis/analytics/events.py`](../src/openjarvis/analytics/events.py): structural allowlist (event name + property name + type validator).

Any failure at either layer → the event or property is silently
dropped. Tests covering the patterns: [`tests/analytics/test_redaction.py`](../tests/analytics/test_redaction.py).

The web app sends no events of its own.

## Where the data goes

Only to the `host` you set in `[analytics]`. There is no default endpoint,
and retention is whatever that PostHog project is configured to keep.
Replacing the local installation ID changes the identifier used for future
events; it does not delete events already sent.

## How identity works

A single UUID v4 is generated when sharing is first enabled and stored at
`~/.openjarvis/anon_id`, so events from one installation can be linked.

Delete the file (`rm ~/.openjarvis/anon_id`) and a fresh UUID will be
generated next time analytics are enabled. Events associated with the
previous UUID remain on the receiving service until deleted there.

## For researchers and contributors

- **Adding an event**: edit `src/openjarvis/analytics/events.py`,
  declare the spec, then update this page. PR review enforces both.
- **Adding a PII pattern**: edit `src/openjarvis/analytics/redaction.py`
  and add a test case in `tests/analytics/test_redaction.py`.
- **Inspecting what your install sends**: run with
  `OPENJARVIS_LOG_LEVEL=DEBUG` and grep for `Analytics`. You'll see
  every event name and (redacted) property dict before it ships.

## Related

- Local telemetry (FLOPs, energy, latency stored in
  `~/.openjarvis/telemetry.db`) is a **separate** subsystem documented
  in [`src/openjarvis/telemetry/`](../src/openjarvis/telemetry/). It
  never leaves the machine and is controlled by `[telemetry]` (not
  `[analytics]`) in `config.toml`.
