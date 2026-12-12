"""Print recent Jarvis conversations with every model step and tool call.

The server log only shows HTTP requests. What the model said, which tools it
called and what they returned is in ``~/.openjarvis/traces.db``.

    .venv\\Scripts\\python.exe scripts\\jarvis_traces.py            # last 10
    .venv\\Scripts\\python.exe scripts\\jarvis_traces.py --since 14:00
    .venv\\Scripts\\python.exe scripts\\jarvis_traces.py -n 3 --full
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
import sys

from openjarvis.core.paths import get_config_dir


def _since(text: str) -> float:
    now = dt.datetime.now()
    for fmt in ("%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            parsed = dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
        if fmt == "%H:%M":
            parsed = now.replace(hour=parsed.hour, minute=parsed.minute, second=0)
        return parsed.timestamp()
    raise SystemExit(f"Cannot read --since {text!r}; use HH:MM or YYYY-MM-DD HH:MM")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-n", type=int, default=10, help="how many conversations")
    ap.add_argument("--since", default="", help="HH:MM today, or YYYY-MM-DD HH:MM")
    ap.add_argument("--full", action="store_true", help="do not shorten texts")
    args = ap.parse_args()
    width = None if args.full else 400

    def cut(text: str) -> str:
        text = " ".join(str(text).split())
        return text if width is None or len(text) <= width else text[:width] + " ..."

    db = get_config_dir() / "traces.db"
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    if args.since:
        rows = con.execute(
            "select trace_id, query, agent, model, result, started_at, ended_at "
            "from traces where started_at >= ? order by started_at",
            (_since(args.since),),
        ).fetchall()
    else:
        rows = con.execute(
            "select trace_id, query, agent, model, result, started_at, ended_at "
            "from traces order by started_at desc limit ?",
            (args.n,),
        ).fetchall()[::-1]
    for trace_id, query, agent, model, result, start, end in rows:
        when = dt.datetime.fromtimestamp(start).strftime("%Y-%m-%d %H:%M:%S")
        print(f"===== {when}  {agent} {model}  {end - start:.1f} s")
        print(f"USER   {cut(query)}")
        steps = con.execute(
            "select step_type, input, output from trace_steps "
            "where trace_id = ? order by step_index",
            (trace_id,),
        ).fetchall()
        seen_generate = set()
        for step_type, raw_in, raw_out in steps:
            out = json.loads(raw_out or "{}")
            if step_type == "generate":
                key = (out.get("content"), json.dumps(out.get("tool_calls")))
                if key in seen_generate:  # each generate step is stored twice
                    continue
                seen_generate.add(key)
                calls = ", ".join(
                    f"{c.get('name')}({c.get('arguments')})"
                    for c in out.get("tool_calls") or []
                )
                tokens = out.get("prompt_tokens", 0)
                print(f"  model  [{tokens} prompt tok] {cut(out.get('content', ''))}")
                if calls:
                    print(f"         calls {cut(calls)}")
            elif step_type == "tool_call":
                inp = json.loads(raw_in or "{}")
                ok = "ok" if out.get("success") else "FAILED"
                print(f"  tool   {inp.get('tool')} {ok}: {cut(out.get('result', ''))}")
        print(f"REPLY  {cut(result)}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
