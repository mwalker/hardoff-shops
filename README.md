# hardoff-shops

Every shop in the HARD OFF group (Hard Off, Off House, Hobby Off, Garage Off,
Mode Off, Book Off and the rest, plus the overseas shops), harvested daily
from [hardoff.co.jp](https://www.hardoff.co.jp/shop/) into
[hardoff-shops.json](hardoff-shops.json).

This replaces a set of Val Town vals that had to split the harvest into
chunks to fit Val Town's time limits.

## Tracking

The repo uses [git scraping](https://simonwillison.net/2020/Oct/9/git-scraping/):
a GitHub Action runs once a day (04:17 in Japan), harvests the shop list, and
commits it if anything changed. The commit message lists shops that opened,
closed, were renamed or moved, followed by every field that changed
([csv-diff](https://github.com/simonw/csv-diff)), so the history doubles as a
feed of changes: [Atom](https://github.com/mwalker/hardoff-shops/commits/main.atom).

### History before December 2026

The history goes back to July 2024. Until December 2026 the harvest ran on
Val Town, and its daily results were replayed into this repo as dated commits
(`scripts/export-valtown.py`, `scripts/backfill.py`). Those commits carry only
the fields the vals recorded: `shop_id`, `name`, `brand`, `domestic`,
`prefecture`, `postcode`, `address`, `lat`, `lng`, `hours`, `telephone`,
`colocated` and `url`. The first harvest by `hardoff-shops.py`, on
2026-12-06, adds the rest, along with the 28 overseas shops and the brands
the vals' search left out (hard gakki, kamerakan, mode off vintage).

Some of the vals' harvests were skipped: where two ran on one day only the
one with more shops was kept, which drops a few that had lost a page of
results. The Netmall links they recorded are left out, being unreliable.

## Data

`hardoff-shops.json` is a list of shops sorted by `shop_id`:

| Field | |
|---|---|
| `shop_id` | The site's id (`?p=` in the shop's URL) |
| `name` | Shop name, as on the site |
| `brand` | Brand logo class, e.g. `hard_off`, `off_house`, `hobby_off`; `null` overseas |
| `domestic` | `false` for overseas shops, which the site's search leaves out |
| `prefecture` | e.g. `北海道`; `null` overseas |
| `postcode`, `address` | Address split from its 〒 postcode |
| `lat`, `lng` | From the shop's Google Maps link |
| `access` | Directions |
| `hours`, `closed` | Opening hours and closing days (営業時間, 定休日), as written |
| `telephone`, `parking` | As written; `parking` is e.g. `60台` |
| `pickup_purchase` | Buys at your home (出張買取) |
| `car_rental` | Lends a car to take purchases home (車の貸出サービス) |
| `complex`, `colocated` | Shares a building with other group shops (複合店), and their ids |
| `netmall` | The shop's page on the Off Mall online store |
| `sns`, `links` | Social media and other links |
| `categories` | What the shop handles (この店舗の取扱商品) |
| `other` | Any detail-table rows not covered above, by heading, so a new row shows up in the diff |
| `url` | The shop's page |

Photos are left out: their URLs change often and would swamp the diffs.

## How it works

`hardoff-shops.py` reads:

1. the shop search with every brand ticked (about 40 pages), for each
   domestic shop's brand and prefecture;
2. the shop sitemap (`wp-sitemap-shop-1.xml`), which adds the overseas shops;
3. every shop's detail page, for everything else.

It makes one request at a time with a second between them, so a run takes
about 20 minutes. It writes `hardoff-shops-YYYY-MM-DD.json`; the workflow
builds the commit message by comparing that with `hardoff-shops.json`, then
replaces it.

A shop whose page still fails after three tries keeps its record from the
last harvest, so a network hiccup doesn't look like a closure. The run fails
without writing anything if more than 20 pages fail or fewer than 1000 shops
are found, which would mean the site has changed.

## Usage

With [uv](https://docs.astral.sh/uv/) (dependencies are inline in the scripts):

```
uv run hardoff-shops.py                    # writes hardoff-shops-<today>.json
uv run hardoff-shops.py --limit 5          # quick test: only 5 detail pages
uv run scripts/generate-commit-message.py  # compare today's file with hardoff-shops.json
```
