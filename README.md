# lotto_results

Unofficial copy of PCSO 6-number lotto results (6/42, 6/45, 6/49, 6/55, 6/58), refreshed
automatically by GitHub Actions, plus the lotto simulator web app that reads them.

- App: https://rheyster.github.io/lotto_results/
- Data: https://rheyster.github.io/lotto_results/api/v1/results.json (also `metadata.json`, `schedule.json`)
- Source of truth is always https://www.pcso.gov.ph/SearchLottoResult.aspx

## One-time setup
1. Push these files to `main`.
2. Settings -> Pages -> Deploy from a branch -> `main` / `/docs`.
3. Actions tab -> "Update PCSO results" -> Run workflow, with `since` = `2022-01-01` (first backfill).
4. After that it runs by itself every night after the 9 PM draw.

If a run turns red, the PCSO website layout probably changed and `scripts/update_results.py` needs a fix.
