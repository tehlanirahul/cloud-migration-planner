"""Command line interface for cloud-migration-planner."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .planner import classify_all, load_inventory, render_plan


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cloud-migration-planner",
        description="Turn a server inventory CSV into a 6Rs-classified, "
                    "dependency-ordered AWS migration wave plan.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan", help="Generate a Markdown migration wave plan")
    plan.add_argument("--inventory", required=True, help="Server inventory CSV")
    plan.add_argument("--output", help="Write the plan to this file instead of stdout")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "plan":
        try:
            servers = load_inventory(args.inventory)
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        plan = render_plan(classify_all(servers))
        if args.output:
            Path(args.output).write_text(plan, encoding="utf-8")
            print(f"Wave plan written to {args.output}")
        else:
            print(plan, end="")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
