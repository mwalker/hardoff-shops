# /// script
# requires-python = ">=3.13"
# dependencies = [
#     "beautifulsoup4",
#     "requests",
# ]
# ///

"""
Harvest the HARD OFF group's shop list (hardoff.co.jp) to a JSON file.

Shops come from two places:

- the shop search, all of Japan with every brand ticked (about 40 pages of
  30), which gives each domestic shop's brand and prefecture;
- the shop sitemap, which also lists the overseas shops the search leaves out.

The search results give each shop's name, address, phone number and
parking. Everything else (coordinates, hours, closing days, categories,
links) is on the shop's detail page, so a detail page is read when:

- the shop is new (not in the previous harvest),
- its name, address, phone number or parking in the search changed,
- its previous record lacks a field (one added to this script since), or
- it's the shop's day in a weekly rotation (see refresh_day),

and otherwise the previous harvest's record is kept, with brand, prefecture
and pickup service updated from the search. So a change seen only on detail
pages, such as new opening hours, shows up within a week; openings, closures,
renames and moves the next day. --full reads every detail page.

Requests are made one at a time with a pause between them: a daily run takes
about 5 minutes, a full one about 20.

A detail page that still fails after retries keeps the shop's record from the
previous harvest (if there is one), so a passing network error doesn't show
up as a closed shop. The run fails, writing nothing, if too many pages fail
or too few shops are found (a sign the site's layout changed).

Usage:
    uv run hardoff-shops.py [--full] [--output FILE] [--previous FILE] [--limit N]

Writes hardoff-shops-YYYY-MM-DD.json by default.
"""

import argparse
import hashlib
import json
import re
import sys
import time
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse

import requests
from bs4 import BeautifulSoup, Tag

BASE_URL = "https://www.hardoff.co.jp"
SITEMAP_URL = f"{BASE_URL}/wp-sitemap-shop-1.xml"
# The site's own search form: all of Japan (a=100), every brand checkbox
# ticked. A brand added to the form later still comes in through the sitemap
# (with its prefecture read from the address), so this needn't be kept exact.
SEARCH_URL = f"{BASE_URL}/shop/list/?a=100&w=&" + "&".join(
    f"t{n}=on" for n in (1, 2, 3, 4, 5, 6, 8, 12, 13, 14, 15, 31, 41, 81)
)
DETAIL_URL = f"{BASE_URL}/shop/detail/?p={{}}"

USER_AGENT = "hardoff-shops (git-scraper; daily, one request at a time)"
DELAY = 1.0  # seconds between requests
RETRIES = 3
TIMEOUT = 30

ROTATION_DAYS = 7
MIN_SHOPS = 1000  # 1149 in December 2026
MAX_DETAIL_FAILURES = 20

session = requests.Session()
session.headers["User-Agent"] = USER_AGENT
_last_request = 0.0


def fetch(url: str) -> str:
    """GET a page politely: spaced out, with retries and backoff."""
    global _last_request
    for attempt in range(1, RETRIES + 1):
        wait = _last_request + DELAY - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_request = time.monotonic()
        try:
            response = session.get(url, timeout=TIMEOUT)
            response.raise_for_status()
            response.encoding = "utf-8"
            return response.text
        except requests.RequestException as e:
            if attempt == RETRIES:
                raise
            print(f"  retrying {url}: {e}", file=sys.stderr)
            time.sleep(5 * attempt)
    raise AssertionError("unreachable")


def text(node: Tag | None) -> str:
    """A node's text with runs of whitespace collapsed ('' for no node)."""
    if node is None:
        return ""
    return re.sub(r"\s+", " ", node.get_text(" ")).strip()


def none_if_empty(value: str) -> str | None:
    return value if value and value != "-" else None


def split_postcode(address: str | None) -> tuple[str | None, str | None]:
    """'〒006-0005 北海道…' → ('006-0005', '北海道…'); overseas: (None, address)."""
    if address:
        m = re.match(r"〒\s*(\d{3}-\d{4})\s*(.*)", address)
        if m:
            return m.group(1), m.group(2) or None
    return None, address


# --- Search results (domestic shops) ---


def parse_search_page(html: str) -> tuple[dict[str, dict], str | None]:
    """Shops on one search page, by shop id, and the next page's URL."""
    soup = BeautifulSoup(html, "html.parser")
    shops = {}
    for ul in soup.select("ul.store_list2"):
        prefecture = None
        for li in ul.find_all("li", recursive=False):
            if "store_list2_name" in (li.get("class") or []):
                prefecture = text(li)
                continue
            link = li.find("a", href=True)
            shop_id = link and parse_qs(urlparse(link["href"]).query).get("p", [None])[0]
            if not shop_id:
                continue
            logo = li.select_one(".store_list2_logo")
            brand = next((c for c in (logo.get("class") or []) if c != "store_list2_logo"), None) if logo else None
            stats = [text(s) for s in li.select(".store_list2_stat span")]
            data = [text(p) for p in li.select(".store_list2_data p")]
            postcode, address = split_postcode(none_if_empty(data[0]) if data else None)
            shops[shop_id] = {
                "name": text(li.select_one(".store_list2_ttl")),
                "postcode": postcode,
                "address": address,
                "telephone": next(
                    (none_if_empty(d.removeprefix("TEL:").strip()) for d in data if d.startswith("TEL:")), None
                ),
                "parking": next(
                    (none_if_empty(d.split("：", 1)[1].strip()) for d in data if d.startswith("駐車場：")), None
                ),
                "brand": brand,
                "prefecture": prefecture,
                "pickup_purchase": next(
                    (s.endswith("○") for s in stats if s.startswith("出張買取")), None
                ),
            }
    next_link = soup.select_one("a.nextpostslink[href]")
    return shops, next_link["href"] if next_link else None


def harvest_search() -> dict[str, dict]:
    shops: dict[str, dict] = {}
    url: str | None = SEARCH_URL
    pages = 0
    while url:
        pages += 1
        if pages > 200:
            raise RuntimeError("more than 200 search pages; is the next-page link looping?")
        page_shops, next_href = parse_search_page(fetch(url))
        shops.update(page_shops)
        print(f"search page {pages}: {len(page_shops)} shops", file=sys.stderr)
        url = urljoin(url, next_href) if next_href else None
    return shops


def harvest_sitemap() -> list[str]:
    xml = fetch(SITEMAP_URL)
    return re.findall(r"<loc>[^<]*/shop/detail/\?p=(\d+)\s*</loc>", xml)


# --- Detail pages ---


def links_in(td: Tag) -> list[str]:
    return [a["href"] for a in td.find_all("a", href=True) if a["href"].startswith("http")]


def parse_detail(shop_id: str, html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    section = soup.select_one("section.detail")
    if section is None:
        raise ValueError("no section.detail on the page")
    name = text(section.select_one("h1.detail_ttl1"))
    if not name:
        raise ValueError("no shop name on the page")

    # The table's rows vary between shops (overseas shops add 関連リンク,
    # some lack SNS), so read them by heading rather than position.
    rows: dict[str, Tag] = {}
    for tr in section.select(".detail_table tr"):
        th, td = tr.find("th"), tr.find("td")
        if th and td:
            rows[text(th)] = td

    def row_text(heading: str) -> str | None:
        td = rows.get(heading)
        return none_if_empty(text(td)) if td else None

    postcode, address = split_postcode(row_text("所在地"))

    lat = lng = None
    access = None
    if "アクセス" in rows:
        td = rows["アクセス"]
        for a in td.find_all("a", href=True):
            q = parse_qs(urlparse(a["href"]).query).get("q", [""])[0]
            m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*", q)
            if m:
                lat, lng = float(m.group(1)), float(m.group(2))
            a.decompose()  # drop the "Google Mapを開く" link text
        access = none_if_empty(text(td))

    telephone = None
    if "電話番号" in rows:
        tel = rows["電話番号"].select_one("a.tel1")
        telephone = text(tel) if tel else row_text("電話番号")

    def link_or_none(heading: str) -> str | None:
        td = rows.get(heading)
        found = links_in(td) if td else []
        return found[0] if found else None

    def yes_no(heading: str) -> bool | None:
        value = row_text(heading)
        if value is None:
            return None
        if value in ("あり", "なし"):
            return value == "あり"
        return value  # unexpected wording: keep it rather than guess

    pickup_row = rows.get("出張買取")
    pickup_purchase = None
    if pickup_row is not None:
        # A "詳細を確認する" button when offered, "実施なし" when not.
        pickup_purchase = "実施なし" not in text(pickup_row)

    selected_logo = section.select_one(".detail_stat_logo_selected")
    brand = None
    if selected_logo:
        brand = next(
            (c for c in selected_logo.get("class") or []
             if c not in ("detail_stat_logo", "detail_stat_logo_selected")),
            None,
        )
    colocated = sorted(
        {
            parse_qs(urlparse(a["href"]).query).get("p", [None])[0]
            for a in section.select("p.detail_stat a[href]")
        }
        - {None, shop_id}
    )

    known = {"所在地", "アクセス", "営業時間", "電話番号", "出張買取", "車の貸出サービス",
             "定休日", "駐車場", "ネット通販", "SNS", "関連リンク"}
    other = {h: text(td) for h, td in rows.items() if h not in known}

    return {
        "name": name,
        "brand": brand,
        "complex": section.select_one(".detail_stat_txt2") is not None
        and "複合店" in text(section.select_one(".detail_stat_txt2")),
        "postcode": postcode,
        "address": address,
        "lat": lat,
        "lng": lng,
        "access": access,
        "hours": row_text("営業時間"),
        "closed": row_text("定休日"),
        "telephone": telephone,
        "parking": row_text("駐車場"),
        "pickup_purchase": pickup_purchase,
        "car_rental": yes_no("車の貸出サービス"),
        "netmall": link_or_none("ネット通販"),
        "sns": links_in(rows["SNS"]) if "SNS" in rows else [],
        "links": links_in(rows["関連リンク"]) if "関連リンク" in rows else [],
        "colocated": colocated,
        "categories": [text(p) for p in soup.select(".item_list .item_list_name")],
        "other": other,
    }


# --- Putting it together ---

FIELD_ORDER = [
    "shop_id", "name", "brand", "domestic", "prefecture", "postcode", "address",
    "lat", "lng", "access", "hours", "closed", "telephone", "parking",
    "pickup_purchase", "car_rental", "complex", "colocated", "netmall", "sns",
    "links", "categories", "other", "url",
]


PREFECTURE = re.compile(r"^(北海道|東京都|(?:京都|大阪)府|.{2,3}県)")


def build_record(shop_id: str, detail: dict, listed: dict | None) -> dict:
    # Japanese addresses start with a 〒 postcode; overseas ones don't.
    domestic = detail["postcode"] is not None
    prefecture = listed["prefecture"] if listed else None
    if domestic and not prefecture:
        m = PREFECTURE.match(detail["address"] or "")
        prefecture = m.group(1) if m else None
    record = {
        "shop_id": shop_id,
        "domestic": domestic,
        "prefecture": prefecture,
        "url": DETAIL_URL.format(shop_id),
        **detail,
    }
    if listed:
        # The search's logo is there for every shop; the detail page's only
        # when the shop shares a building with others.
        record["brand"] = listed["brand"] or detail["brand"]
        if listed["pickup_purchase"] is not None:
            record["pickup_purchase"] = listed["pickup_purchase"]
    return {key: record.get(key) for key in FIELD_ORDER}


# Fields the search shows too: a change in any of them means the shop's
# detail page needs reading again.
SEARCH_FIELDS = ("name", "postcode", "address", "telephone", "parking")


def refresh_day(shop_id: str) -> int:
    """The day of the rotation (0-6) the shop's detail page is re-read on.

    Fixed by a hash of the shop id rather than the shop's place in the list,
    so shops opening and closing don't move anyone else's day: each shop is
    re-read every ROTATION_DAYS days (or 2 × that if a day's run is missed).
    """
    return int(hashlib.sha1(shop_id.encode()).hexdigest(), 16) % ROTATION_DAYS


def detail_reason(shop_id: str, old: dict | None, listed: dict | None, today: date) -> str | None:
    """Why the shop's detail page must be read today, or None to reuse old."""
    if old is None:
        return "new"
    if set(FIELD_ORDER) - old.keys():
        return "missing fields"
    if listed and any(listed[f] != old[f] for f in SEARCH_FIELDS):
        return "changed in search"
    if refresh_day(shop_id) == today.toordinal() % ROTATION_DAYS:
        return "rotation"
    return None


def reuse(old: dict, listed: dict | None) -> dict:
    """The previous record, with what the search shows brought up to date."""
    record = dict(old)
    if listed:
        record["brand"] = listed["brand"] or old["brand"]
        record["prefecture"] = listed["prefecture"] or old["prefecture"]
        if listed["pickup_purchase"] is not None:
            record["pickup_purchase"] = listed["pickup_purchase"]
    return {key: record.get(key) for key in FIELD_ORDER}


def load_previous(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    with path.open() as f:
        return {shop["shop_id"]: shop for shop in json.load(f)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--output", type=Path,
                        default=Path(f"hardoff-shops-{date.today().isoformat()}.json"))
    parser.add_argument("--previous", type=Path, default=Path("hardoff-shops.json"),
                        help="last harvest, reused for shops whose detail page isn't read")
    parser.add_argument("--full", action="store_true",
                        help="read every shop's detail page")
    parser.add_argument("--limit", type=int,
                        help="read at most this many detail pages (for testing; skips the checks)")
    args = parser.parse_args()

    listed = harvest_search()
    sitemap = harvest_sitemap()
    print(f"{len(listed)} shops in the search, {len(sitemap)} in the sitemap", file=sys.stderr)
    shop_ids = sorted(set(listed) | set(sitemap), key=int)

    previous = load_previous(args.previous)
    today = date.today()
    reasons = {}
    for shop_id in shop_ids:
        reason = "full" if args.full else detail_reason(
            shop_id, previous.get(shop_id), listed.get(shop_id), today)
        if reason:
            reasons[shop_id] = reason
    if args.limit:
        reasons = dict(list(reasons.items())[: args.limit])
    counts = {}
    for reason in reasons.values():
        counts[reason] = counts.get(reason, 0) + 1
    print(f"reading {len(reasons)} detail pages: {counts}", file=sys.stderr)
    changed = [k for k, r in reasons.items() if r == "changed in search"]
    if changed:
        print(f"  changed in search: {changed}", file=sys.stderr)

    shops, failures = [], []
    done = 0
    for shop_id in shop_ids:
        if shop_id not in reasons:
            if shop_id in previous:
                shops.append(reuse(previous[shop_id], listed.get(shop_id)))
            continue
        try:
            detail = parse_detail(shop_id, fetch(DETAIL_URL.format(shop_id)))
            shops.append(build_record(shop_id, detail, listed.get(shop_id)))
        except (requests.RequestException, ValueError) as e:
            failures.append(shop_id)
            print(f"  shop {shop_id} failed: {e}", file=sys.stderr)
            if shop_id in previous:
                shops.append(reuse(previous[shop_id], listed.get(shop_id)))
        done += 1
        if done % 100 == 0:
            print(f"{done}/{len(reasons)} detail pages", file=sys.stderr)

    if not args.limit:
        if len(failures) > MAX_DETAIL_FAILURES:
            sys.exit(f"{len(failures)} shop pages failed (over {MAX_DETAIL_FAILURES}); not writing")
        if len(shops) < MIN_SHOPS:
            sys.exit(f"only {len(shops)} shops (under {MIN_SHOPS}); has the site changed? not writing")
        missing_brand = [s["shop_id"] for s in shops if s["domestic"] and not s["brand"]]
        if missing_brand:
            print(f"warning: no brand for {missing_brand}", file=sys.stderr)

    with args.output.open("w") as f:
        json.dump(shops, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"wrote {len(shops)} shops to {args.output}"
          + (f" ({len(failures)} kept from the previous harvest or dropped)" if failures else ""),
          file=sys.stderr)


if __name__ == "__main__":
    main()
