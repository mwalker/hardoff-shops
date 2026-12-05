// Temporary: exports the old HARD OFF harvests (hardoff_scraper_* tables in
// the account SQLite) for the hardoff-shops git back-fill, without going
// through the rate-limited SQLite API. Read-only. Delete once done.
//
//   GET /index              completed harvests, with each one's shop-row id range
//   GET /shops?lo=…&hi=…    shop rows with lo <= id <= hi (at most 20,000)
import { sqlite } from "https://esm.town/v/std/sqlite";

const MAX_ROWS = 20_000;

export default async function (req: Request): Promise<Response> {
  const url = new URL(req.url);

  if (url.pathname === "/index") {
    const [runs, ranges] = await Promise.all([
      sqlite.execute(
        "select id, created_at, updated_at from hardoff_scraper_lists where state = 'completed' order by id",
      ),
      sqlite.execute(
        "select hardoff_scraper_list_id as run, min(id) as lo, max(id) as hi from hardoff_scraper_shops group by hardoff_scraper_list_id",
      ),
    ]);
    const span = new Map(ranges.rows.map(([run, lo, hi]) => [run, { lo, hi }]));
    return Response.json(
      runs.rows.map(([id, created_at, updated_at]) => ({ id, created_at, updated_at, ...span.get(id) })),
    );
  }

  if (url.pathname === "/shops") {
    const lo = Number(url.searchParams.get("lo"));
    const hi = Number(url.searchParams.get("hi"));
    if (!Number.isInteger(lo) || !Number.isInteger(hi) || hi < lo || hi - lo >= MAX_ROWS) {
      return new Response(`lo and hi must be integers, at most ${MAX_ROWS} apart`, { status: 400 });
    }
    const result = await sqlite.execute({
      sql: "select hardoff_scraper_list_id, json from hardoff_scraper_shops where id between ? and ? order by id",
      args: [lo, hi],
    });
    // [run id, shop JSON as stored]
    return Response.json(result.rows);
  }

  return new Response("GET /index or /shops?lo=&hi=", { status: 404 });
}
