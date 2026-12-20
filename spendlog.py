#!/usr/bin/env python3
"""spendlog — a tiny CLI expense tracker for a tight student budget.

No dependencies, Python 3.10+. One JSON file holds everything.

Usage:
    python spendlog.py add 4.50 coffee "oat latte"
    python spendlog.py add 12.00 groceries --category food
    python spendlog.py list
    python spendlog.py list --category coffee
    python spendlog.py month            # totals by category this month
    python spendlog.py month 2026-10   # totals for a given month
    python spendlog.py budget food 200  # monthly budget for a category
    python spendlog.py budgets          # list budgets

Data lives in spendlog.json next to this file (or SPENDLOG_FILE).
"""
import argparse
import json
import math
import os
import sys
from datetime import date

DEFAULT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "spendlog.json")


def data_file() -> str:
    return os.environ.get("SPENDLOG_FILE", DEFAULT_FILE)


def _parse_date(value: str) -> date:
    """Strict YYYY-MM-DD only.

    date.fromisoformat also accepts basic (20261116) and week dates
    (2026-W46-1); stored verbatim, those never match a YYYY-MM month
    prefix, so the expense would silently vanish from month totals.
    """
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("date must be YYYY-MM-DD") from None
    if parsed.isoformat() != value:
        raise ValueError("date must be YYYY-MM-DD")
    return parsed


def _parse_month(value: str) -> str:
    """Strict YYYY-MM with a real month, returned unchanged.

    A loose prefix like 2026-1 would match October-December but not
    January, and 2026-13 would silently total $0 — both look like
    real answers, so reject them instead.
    """
    try:
        parsed = date.fromisoformat(f"{value}-01")
    except (TypeError, ValueError):
        raise ValueError("month must be YYYY-MM") from None
    if f"{parsed.year:04d}-{parsed.month:02d}" != value:
        raise ValueError("month must be YYYY-MM")
    return value


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _validate(data, path: str) -> dict:
    """Check the shape load() promises the rest of the tool.

    The README invites editing spendlog.json by hand, so a typo there
    must produce one clear error, not a traceback from list/month —
    and never a silent overwrite of the only copy of the data.
    """
    def fail(reason: str):
        raise ValueError(f"{path}: {reason}; fix or move it aside, refusing to overwrite it")

    if not isinstance(data, dict):
        fail("top level must be a JSON object")
    expenses = data.get("expenses", [])
    if not isinstance(expenses, list):
        fail('"expenses" must be a list')
    for i, entry in enumerate(expenses, 1):
        if not isinstance(entry, dict):
            fail(f"expense #{i} must be an object")
        try:
            _parse_date(entry.get("date"))
        except ValueError:
            fail(f"expense #{i} has no valid YYYY-MM-DD date")
        if not _is_number(entry.get("amount")) or entry["amount"] <= 0:
            fail(f"expense #{i} amount must be a positive number")
        if not isinstance(entry.get("category"), str) or not entry["category"].strip():
            fail(f"expense #{i} category must be a non-empty string")
        # Same normalisation add_expense applies, so a hand-edited
        # "Food" still counts against the "food" budget.
        entry["category"] = entry["category"].strip().lower()
        if "note" in entry and not isinstance(entry["note"], str):
            fail(f"expense #{i} note must be a string")
        entry.setdefault("note", "")
    budgets = data.get("budgets", {})
    if not isinstance(budgets, dict) or not all(
        _is_number(v) and v > 0 for v in budgets.values()
    ):
        fail('"budgets" must map categories to positive numbers')
    return data


def load(path: str) -> dict:
    if not os.path.exists(path):
        return {"expenses": [], "budgets": {}}
    with open(path, encoding="utf-8") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"{path} is not valid JSON ({exc}); fix or move it aside, "
                "refusing to overwrite it"
            ) from exc
    return _validate(data, path)


def save(path: str, data: dict) -> None:
    # Write beside the target and rename over it, so a crash mid-save
    # cannot truncate the only copy of the data.
    tmp = f"{path}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise



def add_expense(data: dict, amount: float, category: str, note: str = "", when: str = "") -> dict:
    if not math.isfinite(amount) or amount <= 0:
        raise ValueError("amount must be a positive number")
    if not category.strip():
        raise ValueError("category must not be empty")
    entry = {
        "date": _parse_date(when).isoformat() if when else date.today().isoformat(),
        "amount": round(amount, 2),
        "category": category.strip().lower(),
        "note": note.strip(),
    }
    data.setdefault("expenses", []).append(entry)
    return entry


def month_totals(data: dict, month: str) -> dict:
    """Totals per category for a YYYY-MM month."""
    _parse_month(month)
    totals: dict[str, float] = {}
    for e in data.get("expenses", []):
        if e["date"].startswith(month):
            totals[e["category"]] = round(totals.get(e["category"], 0) + e["amount"], 2)
    return totals


def budget_status(data: dict, month: str) -> list[dict]:
    """For each budgeted category: budget, spent, remaining."""
    totals = month_totals(data, month)
    rows = []
    for category, budget in sorted(data.get("budgets", {}).items()):
        spent = totals.get(category, 0.0)
        rows.append({
            "category": category,
            "budget": budget,
            "spent": spent,
            "remaining": round(budget - spent, 2),
        })
    return rows


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="spendlog", description="Tiny CLI expense tracker.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_add = sub.add_parser("add", help="log an expense")
    p_add.add_argument("amount", type=float)
    p_add.add_argument("category")
    p_add.add_argument("note", nargs="?", default="")
    p_add.add_argument("--date", default="", help="YYYY-MM-DD (default: today)")

    p_list = sub.add_parser("list", help="list expenses")
    p_list.add_argument("--category", default="")
    p_list.add_argument("--month", default="", help="YYYY-MM filter")

    p_month = sub.add_parser("month", help="totals by category for a month")
    p_month.add_argument("month", nargs="?", default=date.today().strftime("%Y-%m"))

    p_budget = sub.add_parser("budget", help="set a monthly budget for a category")
    p_budget.add_argument("category")
    p_budget.add_argument("amount", type=float)

    sub.add_parser("budgets", help="list budgets with spending vs remaining")

    args = parser.parse_args(argv)
    path = data_file()
    try:
        data = load(path)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.command == "add":
        try:
            entry = add_expense(data, args.amount, args.category, args.note, args.date)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        save(path, data)
        print(f"logged ${entry['amount']:.2f} [{entry['category']}] {entry['note']} ({entry['date']})")
    elif args.command == "list":
        rows = data.get("expenses", [])
        if args.category:
            rows = [e for e in rows if e["category"] == args.category.strip().lower()]
        if args.month:
            try:
                _parse_month(args.month)
            except ValueError as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
            rows = [e for e in rows if e["date"].startswith(args.month)]
        for e in rows:
            print(f"{e['date']}  ${e['amount']:>8.2f}  [{e['category']:<12}] {e['note']}")
        print(f"{len(rows)} expense(s), total ${sum(e['amount'] for e in rows):.2f}")
    elif args.command == "month":
        try:
            totals = month_totals(data, args.month)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        grand = 0.0
        for category in sorted(totals):
            print(f"{category:<15} ${totals[category]:>8.2f}")
            grand += totals[category]
        print(f"{'TOTAL':<15} ${grand:>8.2f}")
        for row in budget_status(data, args.month):
            flag = "OVER" if row["remaining"] < 0 else "left"
            print(f"budget {row['category']}: ${row['spent']:.2f} / ${row['budget']:.2f} "
                  f"(${abs(row['remaining']):.2f} {flag})")
    elif args.command == "budget":
        if not math.isfinite(args.amount) or args.amount <= 0:
            print("error: amount must be a positive number", file=sys.stderr)
            return 2
        if not args.category.strip():
            print("error: category must not be empty", file=sys.stderr)
            return 2
        data.setdefault("budgets", {})[args.category.strip().lower()] = round(args.amount, 2)
        save(path, data)
        print(f"budget set: {args.category.strip().lower()} ${args.amount:.2f}/month")
    elif args.command == "budgets":
        rows = budget_status(data, date.today().strftime("%Y-%m"))
        if not rows:
            print("no budgets set — use: spendlog budget <category> <amount>")
        for row in rows:
            print(f"{row['category']:<15} spent ${row['spent']:>8.2f} / ${row['budget']:.2f} "
                  f"-> ${row['remaining']:.2f} left")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
