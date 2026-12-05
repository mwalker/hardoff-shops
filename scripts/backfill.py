# /// script
# requires-python = ">=3.13"
# dependencies = [
#     "beautifulsoup4",
#     "csv-diff",
#     "requests",
# ]
# ///

"""
Replay the old Val Town harvests (exported by export-valtown.py) as git
history: one commit per harvest that changed anything, dated when that
harvest finished, with the same commit messages as the daily workflow.

The vals recorded fewer fields than hardoff-shops.py does, so these commits
carry only: shop_id, name, brand, domestic, prefecture, postcode, address,
lat, lng, hours, telephone, colocated and url. The first harvest by
hardoff-shops.py then adds the rest.

The vals' Netmall links are left out: the vals read them from the detail
table's ninth row, which isn't the ネット通販 row for shops with an extra
row above it (58 of them by December 2026), so the history would be full of
links vanishing and reappearing.

Run once, in a clean checkout, before any harvest by hardoff-shops.py has
been committed:

    uv run scripts/backfill.py EXPORT_DIR
"""

import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


harvester = load_module("harvester", HERE.parent / "hardoff-shops.py")
commit_message = load_module("commit_message", HERE / "generate-commit-message.py")

# The vals took the brand from the logo image's alt text; hardoff-shops.py
# uses the logo's class in the search results. Matched up by shop id between
# the last Val Town harvest and the first hardoff-shops.py one.
# Brands seen only in the history (shops since closed) aren't in this table
# and fall back to spaces → underscores, e.g. "book on" → "book_on".
BRANDS = {
    "PC館": "hard_pc",
    "トレカ専門館": "hobby_toreka",
}

FIELDS = [f for f in harvester.FIELD_ORDER if f in {
    "shop_id", "name", "brand", "domestic", "prefecture", "postcode", "address",
    "lat", "lng", "hours", "telephone", "colocated", "url",
}]


def blank_to_none(value):
    if isinstance(value, str):
        value = re.sub(r"\s+", " ", value).strip()
    return value or None


def convert(old: dict) -> dict:
    shop_id = old["shop_id"]
    address = blank_to_none(old.get("address"))
    postcode = None
    if address:
        m = re.match(r"〒\s*(\d{3}-\d{4})\s*(.*)", address)
        if m:
            postcode, address = m.group(1), m.group(2) or None

    lat, lng = old.get("lat"), old.get("lng")
    if lat is None and old.get("latLng"):
        lat, lng = (old["latLng"].split(",") + [None])[:2]
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        lat = lng = None

    telephone = blank_to_none(old.get("telephone"))
    if telephone:
        telephone = telephone.removeprefix("tel:") or None

    brand = blank_to_none(old.get("brand"))
    domestic = postcode is not None
    prefecture = None
    if domestic:
        m = harvester.PREFECTURE.match(address or "")
        prefecture = m.group(1) if m else None

    record = {
        "shop_id": shop_id,
        "name": blank_to_none(old.get("name")),
        "brand": BRANDS.get(brand, brand.replace(" ", "_")) if brand else None,
        "domestic": domestic,
        "prefecture": prefecture,
        "postcode": postcode,
        "address": address,
        "lat": lat,
        "lng": lng,
        "hours": blank_to_none(old.get("hours")),
        "telephone": telephone,
        "colocated": sorted({c for c in old.get("colocatedShops") or [] if c and c != shop_id}),
        "url": harvester.DETAIL_URL.format(shop_id),
    }
    return {key: record[key] for key in FIELDS}


# Same identity as the daily workflow's commits.
AUTOMATED = {
    "GIT_AUTHOR_NAME": "Automated",
    "GIT_AUTHOR_EMAIL": "actions@users.noreply.github.com",
    "GIT_COMMITTER_NAME": "Automated",
    "GIT_COMMITTER_EMAIL": "actions@users.noreply.github.com",
}


def choose_runs(runs: list[dict]) -> list[dict]:
    """One harvest per day, in order. (Takes id, created_at and shop count.)

    From April 2026 the cron often started two harvests a day, and a harvest
    held up by failing chunks could finish the next day, sometimes having lost
    a chunk of 30 shops (which would read as 30 closures and reopenings). So
    for each day a harvest started on, keep the one with the most shops.
    """
    by_day: dict[str, list[dict]] = {}
    for run in runs:
        by_day.setdefault(run["created_at"][:10], []).append(run)
    return [
        max(day_runs, key=lambda r: (r["count"], -r["id"]))
        for _, day_runs in sorted(by_day.items())
    ]


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def main() -> None:
    export = Path(sys.argv[1])
    summaries = []
    for path in export.glob("run-*.json"):
        run = json.loads(path.read_text())
        summaries.append({**{k: run[k] for k in ("id", "created_at", "updated_at")},
                          "count": len(run["shops"]), "path": path})
    runs = choose_runs(summaries)
    current = Path("hardoff-shops.json")
    incoming = Path("hardoff-shops-backfill.json")
    commits = 0

    last = None
    for summary in runs:
        run = json.loads(summary["path"].read_text())
        by_id = {}
        for old in run["shops"]:
            by_id[old["shop_id"]] = convert(old)  # a retried chunk may repeat shops
        shops = [by_id[k] for k in sorted(by_id, key=int)]

        incoming.write_text(json.dumps(shops, ensure_ascii=False, indent=2) + "\n")
        finished = datetime.fromisoformat(run["updated_at"]).replace(tzinfo=timezone.utc)
        if last and finished <= last:  # keep commit dates in order
            finished = last + timedelta(seconds=1)
        last = finished
        message = commit_message.generate(current, incoming, finished)
        incoming.replace(current)

        git("add", str(current))
        if not git("status", "--porcelain", str(current)).strip():
            continue
        stamp = finished.isoformat()
        subprocess.run(
            ["git", "commit", "-q", "-F", "-"], input=message, text=True, check=True,
            env={**os.environ, **AUTOMATED, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp},
        )
        commits += 1
        print(f"run {run['id']} ({run['updated_at']}): {len(shops)} shops, committed",
              file=sys.stderr)

    print(f"{len(runs)} harvests, {commits} commits", file=sys.stderr)


if __name__ == "__main__":
    main()
