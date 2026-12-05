# /// script
# requires-python = ">=3.13"
# dependencies = [
#     "csv-diff",
# ]
# ///

"""
Commit message for a new harvest: shops opened, closed, renamed and moved at
the top, then csv-diff's full list of changes.

Usage:
    uv run scripts/generate-commit-message.py [--date YYYY-MM-DD]

Compares hardoff-shops.json (the last harvest) with
hardoff-shops-YYYY-MM-DD.json (default: today's).
"""

import argparse
import json
from datetime import date, datetime, timezone
from pathlib import Path

import csv_diff

KEY = "shop_id"


def load(path: Path) -> dict[str, dict]:
    with path.open() as f:
        return {shop[KEY]: shop for shop in json.load(f)}


def flatten(shops: dict[str, dict]) -> dict[str, dict]:
    """Lists and objects as JSON text, for csv-diff. (Its own load_json
    escapes non-ASCII, which makes Japanese unreadable in the diff.)"""
    return {
        key: {
            field: json.dumps(value, ensure_ascii=False)
            if isinstance(value, (list, dict)) else value
            for field, value in shop.items()
        }
        for key, shop in shops.items()
    }


def describe(shop: dict) -> str:
    """'101022: ハードオフ札幌西宮の沢店 (hard_off) 北海道札幌市…'"""
    brand = f" ({shop['brand']})" if shop.get("brand") else ""
    address = f" {shop['address']}" if shop.get("address") else ""
    return f"{shop[KEY]}: {shop['name']}{brand}{address}"


def section(title: str, lines: list[str]) -> list[str]:
    return [f"## {title}", "", *lines, ""] if lines else []


def generate(old_file: Path, new_file: Path, when: datetime | None = None) -> str:
    when = when or datetime.now(timezone.utc)
    timestamp = when.strftime("%a %b %d %H:%M:%S UTC %Y")
    new = load(new_file)

    if not old_file.exists():
        return f"{timestamp}\n\nFirst harvest: {len(new)} shops"

    old = load(old_file)
    added = [new[k] for k in sorted(new.keys() - old.keys(), key=int)]
    removed = [old[k] for k in sorted(old.keys() - new.keys(), key=int)]
    both = sorted(old.keys() & new.keys(), key=int)

    renamed = [
        f"{k}: {old[k]['name']} → {new[k]['name']}"
        for k in both if old[k]["name"] != new[k]["name"]
    ]
    moved = [
        f"{k}: {new[k]['name']}: {old[k]['address']} → {new[k]['address']}"
        for k in both if old[k]["address"] != new[k]["address"]
    ]

    detail = csv_diff.human_text(
        csv_diff.compare(flatten(old), flatten(new)), key=KEY
    ).strip()

    parts = [
        timestamp,
        "",
        f"{len(new)} shops ({len(new) - len(old):+d})",
        "",
        *section("New shops", [describe(s) for s in added]),
        *section("Closed shops", [describe(s) for s in removed]),
        *section("Renamed", renamed),
        *section("Moved", moved),
        "## Detailed Changes",
        "",
        detail or "no changes",
    ]
    return "\n".join(parts).rstrip()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--date", default=date.today().isoformat(),
                        help="date of the new harvest file (default: today)")
    args = parser.parse_args()
    try:
        print(generate(Path("hardoff-shops.json"),
                       Path(f"hardoff-shops-{args.date}.json")))
    except BrokenPipeError:
        pass
