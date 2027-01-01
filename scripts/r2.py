"""R2 over its S3-compatible API: one signed GET or PUT of a whole object.

Shared by r2_get_db.py and r2_put_db.py. The S3 API rather than wrangler
because wrangler goes through Cloudflare's REST API, which refuses a token
limited to one bucket ("Object Read & Write") with a 403 "Authentication
error" and accepts only an account-wide Admin one. Setup of the token and the
secrets: cloudflare/R2_SETUP.md.

Credentials come from the environment: R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY
and CLOUDFLARE_ACCOUNT_ID. `R2_ENDPOINT` overrides the endpoint and
`R2_BACKOFF` the retry delays (seconds, comma-separated); both are for the
tests.

Stdlib only: the signing is AWS Signature Version 4, held to AWS's published
examples by test_r2.py.
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

DEFAULT_BACKOFF = (10, 30, 60)  # waits between attempts: 4 attempts in all
TIMEOUT = 120  # seconds without a byte, not for the whole transfer
SQLITE_HEADER = b"SQLite format 3\x00"


class R2Error(Exception):
    """A failed request. `code` is S3's own error code where it sent one."""

    def __init__(self, message: str, status: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code

    @property
    def missing(self) -> bool:
        # By code, not by the 404: a mistyped bucket is a 404 too, and must not
        # read as "no such object yet, start fresh".
        return self.code == "NoSuchKey"

    @property
    def retryable(self) -> bool:
        # A rejected credential or a missing object is an answer, not a hiccup.
        return self.status not in (400, 401, 403, 404)


def _env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise R2Error(f"{name} is not set (see cloudflare/R2_SETUP.md)", status=401)
    return value


def sign(method: str, url: str, headers: dict[str, str], body: bytes,
         key_id: str, secret: str, now: datetime, region: str = "auto") -> dict[str, str]:
    """`headers` plus the SigV4 ones. `url` must be percent-encoded already and
    carry no query string."""
    parts = urllib.parse.urlsplit(url)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    payload_hash = hashlib.sha256(body).hexdigest()
    signed = {k.lower(): v.strip() for k, v in headers.items()}
    signed.update({"host": parts.netloc, "x-amz-date": amz_date,
                   "x-amz-content-sha256": payload_hash})
    names = ";".join(sorted(signed))
    canonical = "\n".join([
        method, parts.path, "",
        *(f"{k}:{signed[k]}" for k in sorted(signed)), "",
        names, payload_hash])

    scope = f"{amz_date[:8]}/{region}/s3/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope,
                         hashlib.sha256(canonical.encode()).hexdigest()])
    key = f"AWS4{secret}".encode()
    for part in scope.split("/"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()

    return {**headers, "x-amz-date": amz_date, "x-amz-content-sha256": payload_hash,
            "Authorization": f"AWS4-HMAC-SHA256 Credential={key_id}/{scope},"
                             f"SignedHeaders={names},Signature={signature}"}


def request(method: str, object_path: str, body: bytes = b"",
            headers: dict[str, str] | None = None) -> bytes:
    """One request for `<bucket>/<key>`; returns the response body, or raises
    R2Error. Databases are tens of MB, so whole bodies are held in memory."""
    key_id, secret = _env("R2_ACCESS_KEY_ID"), _env("R2_SECRET_ACCESS_KEY")
    endpoint = os.environ.get("R2_ENDPOINT") or (
        f"https://{_env('CLOUDFLARE_ACCOUNT_ID')}.r2.cloudflarestorage.com")
    url = f"{endpoint}/{urllib.parse.quote(object_path, safe='/~')}"
    signed = sign(method, url, headers or {}, body, key_id, secret,
                  datetime.now(timezone.utc))
    req = urllib.request.Request(url, data=body if method == "PUT" else None,
                                 headers=signed, method=method)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            # Raises IncompleteRead if the connection drops short of
            # Content-Length.
            return resp.read()
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")
        code = re.search(r"<Code>(.*?)</Code>", text)
        message = re.search(r"<Message>(.*?)</Message>", text)
        detail = ": ".join(m.group(1) for m in (code, message) if m) or text[:200]
        raise R2Error(f"HTTP {e.code} {detail}".strip(), e.code,
                      code.group(1) if code else None) from e
    except (OSError, http.client.HTTPException) as e:
        raise R2Error(f"{type(e).__name__}: {e}") from e


def _backoff() -> list[float]:
    raw = os.environ.get("R2_BACKOFF")
    if raw is None:
        return list(DEFAULT_BACKOFF)
    return [float(x) for x in raw.split(",") if x.strip()]


def with_retries(what: str, attempt_once):
    """`attempt_once()`, again after each wait while it fails retryably.
    Raises the last R2Error."""
    waits = _backoff()
    for attempt, wait in enumerate([*waits, None], start=1):
        try:
            return attempt_once()
        except R2Error as e:
            if wait is None or not e.retryable:
                raise
            print(f"{what}: attempt {attempt}/{len(waits) + 1} failed ({e}); "
                  f"retrying in {wait:g}s", file=sys.stderr)
            time.sleep(wait)
