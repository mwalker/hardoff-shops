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

### Map

[Every shop on a map](https://lite.datasette.io/?install=datasette-cluster-map&s.max_returned_rows=5000&json=https://github.com/mwalker/hardoff-shops/blob/main/hardoff-shops.json&pk=hardoff-shops.shop_id#/data?sql=select%0A++json_object%28%27title%27%2C+name%2C+%27description%27%2C+address%2C+%27link%27%2C+url%29+as+popup%2C%0A++lat%2C+lng%2C+brand%2C+prefecture%0Afrom+%5Bhardoff-shops%5D%0Awhere+lat+is+not+null),
using [Datasette Lite](https://github.com/simonw/datasette-lite) and
[datasette-cluster-map](https://datasette.io/plugins/datasette-cluster-map),
which load the latest `hardoff-shops.json` into your browser. Each marker
links to the shop's page; edit the SQL to filter, e.g. `and brand = 'hard_off'`.
`s.max_returned_rows=5000` raises Datasette's limit of 1000 rows per query,
which would otherwise leave shops off the map.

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

1. the shop search with every brand ticked (about 40 pages), which shows
   each domestic shop's name, brand, prefecture, address, phone number and
   parking;
2. the shop sitemap (`wp-sitemap-shop-1.xml`), which adds the overseas shops;
3. shop detail pages, for everything else (coordinates, hours, closing
   days, categories, links).

Detail pages are read for new shops, shops whose entry in the search
changed, and a seventh of the rest in rotation, so every shop's page is
re-read once a week. Each shop's day in the rotation comes from a hash of
its id, so it doesn't move as shops open and close. Other shops keep their
record from the last harvest. Openings, closures, renames and moves show up
the next day; a change seen only on a detail page, such as new opening
hours, within a week (two, if the Action misses that shop's day).

A full refresh reads every detail page. The workflow does one when
`hardoff-shops.py` changes, so a parsing fix reaches every shop at once, and
you can start one from the Actions tab (Run workflow → full).

Requests are made one at a time with a second between them: a daily run
takes about 3 minutes, a full one about 20. It writes `hardoff-shops-YYYY-MM-DD.json`; the workflow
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
uv run hardoff-shops.py --full             # read every detail page
uv run hardoff-shops.py --limit 5          # quick test: at most 5 detail pages
uv run scripts/generate-commit-message.py  # compare today's file with hardoff-shops.json
```
