"""Download the catalog PDFs listed in catalogs.csv from Google Drive.

Usage: python fetch_catalogs.py OUT_DIR [brand ...]      e.g. python fetch_catalogs.py /tmp/catalogs Seco Hertel

Files are fetched by Drive ID (drive.usercontent.google.com, which the cncpal environment allows) and
checked against the size in catalogs.csv. Catalog PDFs stay out of git; this list is how a session
finds them again.
"""
import csv
import os
import sys
import urllib.request


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    out, brands = sys.argv[1], [b.lower() for b in sys.argv[2:]]
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "catalogs.csv"), newline="") as f:
        rows = [r for r in csv.DictReader(f) if not brands or any(b in r["brand"].lower() for b in brands)]
    for r in rows:
        path = os.path.join(out, r["file"])
        if os.path.exists(path) and os.path.getsize(path) == int(r["size_bytes"]):
            print(f"have  {r['file']}")
            continue
        url = f"https://drive.usercontent.google.com/download?id={r['drive_id']}&export=download&confirm=t"
        urllib.request.urlretrieve(url, path)
        ok = os.path.getsize(path) == int(r["size_bytes"])
        print(f"{'ok   ' if ok else 'SIZE MISMATCH'} {r['file']}")


if __name__ == "__main__":
    main()
