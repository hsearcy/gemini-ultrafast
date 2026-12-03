"""CLI entrypoint for Gemini Ultrafast (agent-friendly `run` + local `ui` inspector)."""

import argparse
import json
import sys

from .agent import Agent
from .demo import load_environment
from .demo import main as ui_main
from .questions import MAX_STEPS


def summarize_state(state, *, target_id=None, kept_open=False, error=None):
    page = state.get("page") or {}
    decisions = state.get("decisions") or []
    text_calls = state.get("text_calls") or []
    decision_input = sum((d.get("usage") or {}).get("total_input_tokens", 0) for d in decisions)
    text_input = sum((t.get("usage") or {}).get("promptTokenCount", 0) for t in text_calls)
    text_output = sum((t.get("usage") or {}).get("candidatesTokenCount", 0) for t in text_calls)
    # Paid-tier list pricing (USD): Decision 1 $0.10/1M in; 3.5 Flash-Lite $0.30/1M in, $2.50/1M out.
    est_cost = (decision_input * 0.10 + text_input * 0.30 + text_output * 2.50) / 1_000_000
    fields = []
    seen = set()
    for action in page.get("actions") or []:
        if action.get("kind") in {"fill", "select"} or action.get("role") in {
            "textbox",
            "searchbox",
            "combobox",
            "checkbox",
            "radio",
        }:
            key = (action.get("label"), action.get("value"), action.get("checked"))
            if key in seen:
                continue
            seen.add(key)
            entry = {"label": action.get("label", ""), "role": action.get("role", "")}
            if action.get("value"):
                entry["value"] = action["value"]
            if "checked" in action:
                entry["checked"] = action["checked"]
            fields.append(entry)
    history = [
        {
            "step": h.get("step"),
            "operation": h.get("operation"),
            "action": h.get("action"),
            "text": h.get("text"),
            "latency_ms": h.get("latency_ms"),
            "page_changed": h.get("page_changed"),
        }
        for h in (state.get("history") or [])
    ]
    return {
        "status": "error" if error else state.get("status", "unknown"),
        "url": page.get("url"),
        "title": page.get("title"),
        "target_id": target_id if kept_open else None,
        "kept_open": kept_open,
        "elapsed_ms": state.get("elapsed_ms", 0),
        "actions_taken": len(history),
        "history": history,
        "fields": fields[:25],
        "text_excerpt": (page.get("text") or "")[:1500],
        "usage": {
            "decision_calls": len(decisions),
            "decision_input_tokens": decision_input,
            "text_calls": len(text_calls),
            "text_input_tokens": text_input,
            "text_output_tokens": text_output,
            "estimated_cost_usd": round(est_cost, 6),
        },
        "error": error,
    }


def run_task(args):
    load_environment(args.env_file)
    agent = None
    error = None
    try:
        agent = Agent(args.url, args.goal, max_steps=args.max_steps)
        for state in agent.run():
            if not args.json or args.verbose:
                last = state["history"][-1] if state["history"] else {}
                out = sys.stderr if args.json else sys.stdout
                action_desc = last.get("action", "")
                if last.get("text"):
                    action_desc = f"{action_desc} {last['text']!r}"
                print(
                    f"{state['elapsed_ms']:>5} ms  {len(state['history']):>2} actions  "
                    f"{state['status']:<7}  {action_desc}",
                    file=out,
                    flush=True,
                )
    except Exception as exc:
        error = str(exc)
    finally:
        target_id = agent.browser.target if agent else None
        snapshot = agent.snapshot() if agent else {}
        if agent and not args.keep_open:
            agent.close()

    summary = summarize_state(snapshot, target_id=target_id, kept_open=bool(args.keep_open and target_id), error=error)
    if args.json:
        print(json.dumps(summary, indent=2), flush=True)
    else:
        if summary["url"]:
            print(summary["url"], flush=True)
        if summary["target_id"]:
            print(f"target_id={summary['target_id']}", flush=True)
        if error:
            print(f"error: {error}", file=sys.stderr, flush=True)

    if error:
        return 1
    return 0 if summary["status"] == "done" else 2


def build_parser():
    parser = argparse.ArgumentParser(
        prog="gfast",
        description="Gemini Ultrafast browser agent (Gemini Decision 1 + Gemini Flash-Lite + Browser Harness).",
    )
    sub = parser.add_subparsers(dest="command")

    run_p = sub.add_parser("run", help="Run a browser task from a URL and natural-language goal.")
    run_p.add_argument("--url", required=True, help="Starting URL to open.")
    run_p.add_argument("--goal", action="append", required=True, help="Natural-language goal (repeatable).")
    run_p.add_argument("--keep-open", action="store_true", help="Leave the browser tab open and return its target_id.")
    run_p.add_argument("--json", action="store_true", help="Emit a structured JSON summary on stdout.")
    run_p.add_argument(
        "--max-steps",
        type=int,
        default=MAX_STEPS,
        help=f"Maximum browser actions (default {MAX_STEPS}).",
    )
    run_p.add_argument("--env-file", default=None, help="Explicit .env file path.")
    run_p.add_argument("--verbose", action="store_true", help="Stream step logs to stderr when --json is enabled.")

    sub.add_parser("ui", help="Launch the local loopback web inspector (default when no subcommand is given).")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command in (None, "ui"):
        ui_main()
        return 0
    if args.command == "run":
        code = run_task(args)
        if argv is None:
            raise SystemExit(code)
        return code
    parser.print_help()
    return 1


if __name__ == "__main__":
    main()
