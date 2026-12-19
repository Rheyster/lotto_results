#!/usr/bin/env python3
"""
Fetch PCSO 6-number lotto results (6/42, 6/45, 6/49, 6/55, 6/58) from the
official PCSO website and merge them into docs/api/v1/results.json.

Usage:
    python scripts/update_results.py                  # last 10 days (daily job)
    python scripts/update_results.py --since 2022-01-01   # backfill, month by month
"""
import argparse
import json
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from PCSOLotto import PCSOLotto

OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "api" / "v1"
PHT = timezone(timedelta(hours=8))

GAMES = {  # id -> max number
    "6/42": 42,
    "6/45": 45,
    "6/49": 49,
    "6/55": 55,
    "6/58": 58,
}

SCHEDULE = [
    {"game": "6/42", "days": ["Tue", "Thu", "Sat"], "time": "9:00 PM PHT"},
    {"game": "6/45", "days": ["Mon", "Wed", "Fri"], "time": "9:00 PM PHT"},
    {"game": "6/49", "days": ["Tue", "Thu", "Sun"], "time": "9:00 PM PHT"},
    {"game": "6/55", "days": ["Mon", "Wed", "Sat"], "time": "9:00 PM PHT"},
    {"game": "6/58", "days": ["Tue", "Fri", "Sun"], "time": "9:00 PM PHT"},
]


def game_id(name: str):
    m = re.search(r"\b6/(42|45|49|55|58)\b", name or "")
    return f"6/{m.group(1)}" if m else None


def parse_jackpot(text):
    cleaned = re.sub(r"[^\d.]", "", str(text or ""))
    try:
        return int(round(float(cleaned))) if cleaned else None
    except ValueError:
        return None


def normalise(raw: dict) -> list:
    """Turn the scraper's {date: {game: row}} dict into flat rows."""
    rows = []
    for _date, games in raw.items():
        for _name, r in games.items():
            gid = game_id(r.get("lotto_game", ""))
            if not gid:
                continue
            try:
                nums = sorted({int(n) for n in r["combinations"]})
                d = datetime.strptime(r["draw_date"], "%Y/%m/%d").strftime("%Y-%m-%d")
            except (KeyError, ValueError, TypeError):
                continue
            if len(nums) != 6 or nums[0] < 1 or nums[-1] > GAMES[gid]:
                print(f"  skipped odd row: {r}", file=sys.stderr)
                continue
            rows.append({
                "game": gid,
                "game_name": r.get("lotto_game"),
                "date": d,
                "numbers": nums,
                "jackpot": parse_jackpot(r.get("jackpot")),
                "winners": int(r.get("winners") or 0),
            })
    return rows


def fetch_range(start: date, end: date, retries: int = 3) -> list:
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            raw = PCSOLotto().results(
                start_date=start.strftime("%Y/%m/%d"),
                end_date=end.strftime("%Y/%m/%d"),
                peso_sign=False,
            )
            return normalise(raw)
        except Exception as exc:  # network error, site layout change, etc.
            last_err = exc
            print(f"  attempt {attempt} failed for {start}..{end}: {exc}", file=sys.stderr)
            time.sleep(5 * attempt)
    raise RuntimeError(f"Could not fetch {start}..{end}: {last_err}")


def month_chunks(start: date, end: date):
    cur = start
    while cur <= end:
        nxt = (cur.replace(day=28) + timedelta(days=4)).replace(day=1)
        yield cur, min(nxt - timedelta(days=1), end)
        cur = nxt


def merge(existing: list, incoming: list) -> list:
    by_key = {(r["game"], r["date"]): r for r in existing}
    for r in incoming:
        by_key[(r["game"], r["date"])] = r  # newer scrape wins (jackpot/winners can be corrected)
    return sorted(by_key.values(), key=lambda r: (r["date"], r["game"]), reverse=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", help="Backfill start date YYYY-MM-DD")
    ap.add_argument("--days", type=int, default=10, help="Days to look back on a normal run")
    args = ap.parse_args()

    today = datetime.now(PHT).date()
    start = datetime.strptime(args.since, "%Y-%m-%d").date() if args.since else today - timedelta(days=args.days)

    results_path = OUT_DIR / "results.json"
    existing = []
    if results_path.exists():
        existing = json.loads(results_path.read_text(encoding="utf-8")).get("results", [])

    incoming = []
    for s, e in month_chunks(start, today):
        print(f"Fetching {s} .. {e}")
        incoming += fetch_range(s, e)
        time.sleep(2)  # be gentle with pcso.gov.ph

    if not incoming and not args.since:
        # PCSO draws 5 six-number games several times a week, so 10 days with nothing
        # almost certainly means the website layout changed. Fail loudly.
        print("ERROR: no 6-number results parsed. PCSO site may have changed.", file=sys.stderr)
        return 2

    merged = merge(existing, incoming)
    if merged == existing:
        print("No changes.")
        return 0

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    results_path.write_text(json.dumps({"results": merged}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (OUT_DIR / "metadata.json").write_text(json.dumps({
        "version": "v1",
        "updated_at": now,
        "latest_draw_date": merged[0]["date"] if merged else None,
        "rows": len(merged),
        "source": "https://www.pcso.gov.ph/SearchLottoResult.aspx",
        "note": "Unofficial copy scraped from the PCSO website. The PCSO website is the final authority.",
    }, indent=2), encoding="utf-8")
    (OUT_DIR / "schedule.json").write_text(json.dumps(SCHEDULE, indent=2), encoding="utf-8")
    print(f"Wrote {len(merged)} rows ({len(merged) - len(existing)} new).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
