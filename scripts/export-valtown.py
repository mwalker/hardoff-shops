# /// script
# requires-python = ">=3.13"
# dependencies = [
#     "requests",
# ]
# ///

"""
Export the old Val Town harvests (July 2024 to December 2026) for
backfill.py.

The Val Town vals (handoff_scraper_list, hardoff_scraper_shop) kept every
daily harvest in the account's SQLite database. The SQLite API rate-limits a
bulk read like this, so it goes through a temporary HTTP val inside Val Town
instead (hardoff_export, source in valtown/hardoff_export.http.ts):

    GET /index             completed harvests with their shop-row id ranges
    GET /shops?lo=&hi=     shop rows by id range, at most 20,000

This writes run-<id>.json to the output folder for each completed harvest:
its start and finish times and its shops as the vals recorded them. Harvests
already exported are skipped, so it can be re-run after a failure.

Usage:
    uv run scripts/export-valtown.py VAL_URL OUTPUT_DIR
"""

import json
import sys
import time
from pathlib import Path

import requests

MAX_ROWS = 20_000  # the val's limit per request
PAUSE = 1  # seconds between requests


def get(url: str, **params) -> list:
    for attempt in range(5):
        response = requests.get(url, params=params, timeout=120)
        if response.ok:
            time.sleep(PAUSE)
            return response.json()
        print(f"  {response.status_code}: {response.text[:200]}", file=sys.stderr)
        time.sleep(10 * 2 ** attempt)
    response.raise_for_status()
    raise AssertionError("unreachable")


def main() -> None:
    val, out = sys.argv[1].rstrip("/"), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)

    runs = [r for r in get(f"{val}/index") if r.get("lo") is not None]
    todo = [r for r in runs if not (out / f"run-{r['id']}.json").exists()]
    print(f"{len(runs)} completed harvests, {len(todo)} to export", file=sys.stderr)

    # Each harvest's rows are contiguous, so take consecutive harvests
    # together while their combined span fits in one request.
    while todo:
        batch = [todo.pop(0)]
        while todo and todo[0]["hi"] - batch[0]["lo"] < MAX_ROWS:
            batch.append(todo.pop(0))
        rows = get(f"{val}/shops", lo=batch[0]["lo"], hi=batch[-1]["hi"])
        for run in batch:
            shops = [json.loads(shop) for run_id, shop in rows if run_id == run["id"]]
            record = {k: run[k] for k in ("id", "created_at", "updated_at")} | {"shops": shops}
            (out / f"run-{run['id']}.json").write_text(json.dumps(record, ensure_ascii=False))
            print(f"run {run['id']} ({run['created_at']}): {len(shops)} shops", file=sys.stderr)


if __name__ == "__main__":
    main()
