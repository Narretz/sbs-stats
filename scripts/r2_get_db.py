#!/usr/bin/env python3
"""Download a dataset's DB from R2 for a CI job — or fail the job.

    python3 scripts/r2_get_db.py russia-ukraine-war/cit-civilians.db data/cit-civilians.db
    python3 scripts/r2_get_db.py <bucket>/<key> <file> --allow-missing   # a new dataset's first run

Every update workflow downloads its DB, adds to it and uploads it back
(r2_put_db.py), so a download that fails while the job carries on is how a
dataset's history gets replaced by one run's worth of rows: the ingest finds no
file, starts an empty DB, fills it from its incremental window and the upload
puts that over the real object.

So this:
  - retries a failed download with backoff, and fails if it keeps failing
    (rejected credentials fail at once: waiting doesn't fix those);
  - fails on a missing object too, unless `--allow-missing` is given — an
    established dataset whose object is gone needs a restore, not a fresh
    start; only a brand-new dataset's first run wants the flag;
  - downloads to `<file>.part` and moves it into place only once it is a
    non-empty SQLite file, so a failed or truncated download never leaves
    anything at `<file>` for the ingest to open.

Over R2's S3-compatible API; r2.py has the credentials it needs. "Missing" is
S3's `NoSuchKey` and nothing else — a missing bucket is an error.

Stdlib only.
"""

from __future__ import annotations

import argparse
import os
import sys

import r2

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_MISSING = 2


def _get(object_path: str) -> bytes:
    body = r2.request("GET", object_path)
    if not body.startswith(r2.SQLITE_HEADER):
        raise r2.R2Error("download succeeded but is not a SQLite file (empty or truncated?)")
    return body


def fetch(object_path: str, dest: str, allow_missing: bool = False) -> int:
    """Download `object_path` to `dest`. Returns one of the EXIT_* codes."""
    try:
        body = r2.with_retries("r2_get_db", lambda: _get(object_path))
    except r2.R2Error as e:
        if e.missing and allow_missing:
            print(f"r2_get_db: {object_path} is not on R2 — starting fresh "
                  "(--allow-missing)", file=sys.stderr)
            return EXIT_OK
        if e.missing:
            print(f"r2_get_db: {object_path} is not on R2. Refusing to start the "
                  "dataset over: its history lives only there, so a missing object "
                  "means it needs restoring. For a brand-new dataset's first run, "
                  "pass --allow-missing.", file=sys.stderr)
            return EXIT_MISSING
        print(f"r2_get_db: giving up on {object_path} ({e}). Failing the job rather "
              "than letting the ingest run against an empty DB and upload it over "
              "the real one.", file=sys.stderr)
        return EXIT_FAILED

    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    part = dest + ".part"
    with open(part, "wb") as f:
        f.write(body)
    os.replace(part, dest)
    print(f"r2_get_db: {object_path} → {dest} ({len(body):,} bytes)", file=sys.stderr)
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("object", help="<bucket>/<key>")
    ap.add_argument("file", help="where to put it")
    ap.add_argument("--allow-missing", action="store_true",
                    help="a missing object is a fresh start, not an error "
                         "(a new dataset's first run only)")
    args = ap.parse_args(argv)
    return fetch(args.object, args.file, allow_missing=args.allow_missing)


if __name__ == "__main__":
    sys.exit(main())
