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

import requests
from PCSOLotto import PCSOLotto

try:  # makes HTTP requests look like real Chrome (Akamai blocks plain python-requests)
    from curl_cffi import requests as cffi_requests
except ImportError:  # pragma: no cover
    cffi_requests = None

PCSO_URL = "https://www.pcso.gov.ph/SearchLottoResult.aspx"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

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


class ChromeHTTP:
    """Tiny requests-like get/post that behaves like Chrome at the TLS level."""

    def __init__(self):
        self.session = cffi_requests.Session(impersonate="chrome")

    def get(self, url, headers=None, **kw):
        return self.session.get(url, timeout=60, **kw)

    def post(self, url=None, data=None, headers=None, **kw):
        return self.session.post(url, data=data, timeout=60, **kw)


HTTP = None


def setup_http():
    """Use Chrome impersonation if available, and make the PCSOLotto package use it too."""
    global HTTP
    if cffi_requests is None:
        print("curl_cffi not installed; falling back to plain requests (likely to be blocked).", file=sys.stderr)
        HTTP = requests
        return
    HTTP = ChromeHTTP()
    sys.modules["PCSOLotto.PCSOLotto"].requests = HTTP
    print("Using Chrome-impersonating HTTP client.")


def preflight() -> bool:
    """Load the PCSO search page once and say clearly what came back."""
    try:
        r = HTTP.get(PCSO_URL, headers={"user-agent": UA, "accept-language": "en-US,en;q=0.9"})
    except Exception as exc:
        print(f"PREFLIGHT: could not reach {PCSO_URL}: {exc}", file=sys.stderr)
        return False
    ok = "__VIEWSTATE" in r.text and "__EVENTVALIDATION" in r.text
    print(f"PREFLIGHT: HTTP {r.status_code}, final URL {r.url}, {len(r.text)} bytes, search form found: {ok}")
    if not ok:
        snippet = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text))[:400]
        print(f"PREFLIGHT: server headers: { {k: v for k, v in r.headers.items() if k.lower() in ('server', 'cf-ray', 'content-type')} }", file=sys.stderr)
        print(f"PREFLIGHT: page text starts with: {snippet}", file=sys.stderr)
    return ok


def fetch_range(start: date, end: date, retries: int = 3) -> list:
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            raw = PCSOLotto(headers=UA).results(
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

    setup_http()
    if not preflight():
        print("ERROR: PCSO did not return its search form to this machine (see PREFLIGHT lines above).", file=sys.stderr)
        return 3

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
