#!/usr/bin/env python3
"""Upload a dataset's DB to R2 — or fail the job.

    python3 scripts/r2_put_db.py russia-ukraine-war/cit-civilians.db data/cit-civilians.db

The counterpart of r2_get_db.py, over the same S3-compatible API (r2.py has
the credentials it needs). Retries a failed upload with backoff: a PUT replaces
the whole object or nothing, so repeating one is safe. Refuses a file that is
not a SQLite database, since this overwrites the object the history lives in.

Stdlib only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import r2

CONTENT_TYPE = "application/vnd.sqlite3"


def upload(object_path: str, src: str) -> int:
    try:
        body = Path(src).read_bytes()
    except OSError as e:
        print(f"r2_put_db: cannot read {src}: {e}", file=sys.stderr)
        return 1
    if not body.startswith(r2.SQLITE_HEADER):
        print(f"r2_put_db: {src} is not a SQLite file ({len(body):,} bytes). "
              f"Refusing to put it over {object_path}.", file=sys.stderr)
        return 1
    try:
        r2.with_retries("r2_put_db", lambda: r2.request(
            "PUT", object_path, body, {"Content-Type": CONTENT_TYPE}))
    except r2.R2Error as e:
        print(f"r2_put_db: could not upload {src} to {object_path}: {e}", file=sys.stderr)
        return 1
    print(f"r2_put_db: {src} → {object_path} ({len(body):,} bytes)", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("object", help="<bucket>/<key>")
    ap.add_argument("file", help="the DB to upload")
    args = ap.parse_args(argv)
    return upload(args.object, args.file)


if __name__ == "__main__":
    sys.exit(main())
