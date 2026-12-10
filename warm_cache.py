"""Fill the site's saved answers (page_cache) for every material, so even a first visit is fast.

The site's summaries (material overview, brand comparison, best picks) and the speeds page's estimated rows
are kept in page_cache once worked out. A catalog load empties the cache (machinability.py refreshes the
summary, which truncates it), so after a load the first visit to each material would be slow again: this
script asks for each one in advance, the same way the site does.

Per material: the overview (which also says which operations it has), the brand comparison, and for each of
its operations the best picks and the estimated speeds rows. Already-saved answers come back at once, so the
script can be stopped and run again; it picks up where it left off.

Usage: python warm_cache.py [--workers N] [--only 1.7225,1.4301]
Takes a few hours for all ~1,450 materials with 4 workers; the site works normally meanwhile.
"""
import argparse
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from cncpal_common import get_supabase


def call(db, fn, args, tries=4):
    for i in range(tries):
        try:
            return db.rpc(fn, args).execute().data
        except Exception as e:  # timeouts and dropped connections on the hosted database: wait and retry
            if i == tries - 1:
                raise
            time.sleep(5 * (i + 1))


def warm(db, wnr):
    ov = call(db, "material_overview_c", {"p_wnr": wnr, "p_hrc": None}) or []
    call(db, "brand_comparison_c", {"p_wnr": wnr, "p_hrc": None})
    apps = sorted({r["application"] for r in ov})
    for app in apps:
        call(db, "best_picks_c", {"p_wnr": wnr, "p_application": app, "p_hrc": None})
        call(db, "material_estimates_c", {"p_wnr": wnr, "p_application": app, "p_hrc": None})
    return len(apps)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--only", default="", help="comma-separated W.-Nr. to warm instead of all")
    a = ap.parse_args()
    db = get_supabase()
    if a.only:
        wnrs = [w.strip() for w in a.only.split(",") if w.strip()]
    else:
        wnrs, off = [], 0
        while True:
            page = db.table("materials").select("wnr").order("wnr").range(off, off + 999).execute().data
            wnrs += [r["wnr"] for r in page]
            if len(page) < 1000:
                break
            off += 1000
    t0, done, failed = time.time(), 0, []
    with ThreadPoolExecutor(a.workers) as ex:
        futs = {ex.submit(warm, db, w): w for w in wnrs}
        for f in as_completed(futs):
            done += 1
            try:
                f.result()
            except Exception as e:
                failed.append(futs[f])
                print(f"  {futs[f]}: {str(e)[:120]}")
            if done % 25 == 0 or done == len(wnrs):
                print(f"{done}/{len(wnrs)} materials, {time.time() - t0:.0f} s", flush=True)
    print(f"done: {len(wnrs) - len(failed)} warmed, {len(failed)} failed" + (f" ({', '.join(failed[:20])})" if failed else ""))


if __name__ == "__main__":
    main()
