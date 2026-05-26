"""
Eval CLI entry point.

Usage
-----
    python -m evals.run_eval --eval retrieval
    python -m evals.run_eval --eval retrieval --cases 1
    python -m evals.run_eval --list

Examples
--------
    cd c:\\Users\\Raph\\Prj\\ai_trainer
    python -m evals.run_eval --eval retrieval --cases 1
"""

from __future__ import annotations

import argparse
import asyncio
import sys

_SUITES = {
    "retrieval":       "evals.suites.retrieval",
    "concept":         "evals.suites.concept",
    "module_content":  "evals.suites.module_content",
}


def _list_evals() -> None:
    print("Available evals:")
    for name in _SUITES:
        print(f"  {name}")


async def _run(eval_name: str, max_cases: int | None) -> None:
    module_path = _SUITES[eval_name]
    import importlib
    module = importlib.import_module(module_path)
    await module.run(max_cases=max_cases)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run curriculum agent evals")
    parser.add_argument("--eval", metavar="NAME", help="Eval suite to run")
    parser.add_argument("--cases", type=int, default=None, metavar="N", help="Limit to first N cases")
    parser.add_argument("--list", action="store_true", help="List available evals")
    args = parser.parse_args()

    if args.list:
        _list_evals()
        return

    if not args.eval:
        parser.print_help()
        sys.exit(1)

    if args.eval not in _SUITES:
        print(f"Unknown eval '{args.eval}'. Available: {', '.join(_SUITES)}")
        sys.exit(1)

    asyncio.run(_run(args.eval, args.cases))


if __name__ == "__main__":
    main()
