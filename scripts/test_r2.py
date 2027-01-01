"""scripts/r2_get_db.py and r2_put_db.py against a local HTTP server that plays
out a script of outcomes, one per request; plus r2.sign() against the worked
examples in AWS's SigV4 documentation."""

import os
import sqlite3
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(__file__))
import r2  # noqa: E402
import r2_get_db  # noqa: E402
import r2_put_db  # noqa: E402

ERRORS = {
    "error": (500, "InternalError"),
    "missing": (404, "NoSuchKey"),
    "no-bucket": (404, "NoSuchBucket"),
    "denied": (403, "AccessDenied"),
}


class FakeR2(HTTPServer):
    def __init__(self, db: bytes):
        super().__init__(("127.0.0.1", 0), Handler)
        self.db = db
        self.outcomes: list[str] = []
        self.requests: list[tuple] = []  # (method, path, headers, body)


class Handler(BaseHTTPRequestHandler):
    def _answer(self):
        srv = self.server
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        srv.requests.append((self.command, self.path, self.headers, body))
        outcome = srv.outcomes.pop(0)
        if outcome in ERRORS:
            status, code = ERRORS[outcome]
            out = f"<Error><Code>{code}</Code><Message>no</Message></Error>".encode()
            length = len(out)
        else:
            status, out = 200, srv.db if self.command == "GET" else b""
            length = len(out)
            if outcome == "not-a-db":
                out, length = b"SQLite", 6
            elif outcome == "cut-off":
                out = out[:100]
        self.send_response(status)
        self.send_header("Content-Length", str(length))
        self.end_headers()
        self.wfile.write(out)

    do_GET = do_PUT = _answer

    def log_message(self, *args):
        pass


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "source.db"
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE reports (id INTEGER)")
        c.execute("INSERT INTO reports VALUES (1)")
    return path


@pytest.fixture
def server(db, monkeypatch):
    srv = FakeR2(db.read_bytes())
    threading.Thread(target=srv.serve_forever, args=(0.01,), daemon=True).start()
    monkeypatch.setenv("R2_ENDPOINT", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("R2_BACKOFF", "0,0,0")
    monkeypatch.setenv("R2_ACCESS_KEY_ID", "key-id")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "secret")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def get(server, tmp_path):
    """Returns play(outcomes) → (exit code, dest path, number of requests)."""
    def play(outcomes, allow_missing=False, dest=None):
        dest = dest or tmp_path / "data" / "x.db"
        server.outcomes = list(outcomes)
        code = r2_get_db.fetch("bucket/x.db", str(dest), allow_missing=allow_missing)
        assert not Path(str(dest) + ".part").exists()
        return code, dest, len(server.requests)
    return play


def _rows(path):
    with sqlite3.connect(path) as c:
        return c.execute("SELECT COUNT(*) FROM reports").fetchone()[0]


# ── signing ──────────────────────────────────────────────────────────────────
# "Signature Calculations for the Authorization Header", Amazon S3 API
# Reference: the GET Object and PUT Object examples.

AWS = {"key_id": "AKIAIOSFODNN7EXAMPLE",
       "secret": "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
       "now": datetime(2013, 5, 24, tzinfo=timezone.utc), "region": "us-east-1"}


def test_sign_matches_awss_get_example():
    h = r2.sign("GET", "https://examplebucket.s3.amazonaws.com/test.txt",
                {"Range": "bytes=0-9"}, b"", **AWS)
    assert h["Authorization"] == (
        "AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request,"
        "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date,"
        "Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41")


def test_sign_matches_awss_put_example():
    h = r2.sign("PUT", "https://examplebucket.s3.amazonaws.com/test%24file.text",
                {"Date": "Fri, 24 May 2013 00:00:00 GMT",
                 "x-amz-storage-class": "REDUCED_REDUNDANCY"},
                b"Welcome to Amazon S3.", **AWS)
    assert h["Authorization"].endswith(
        "Signature=98ad721746da40c64f1a55b78f14c238d841ea1380cd77a1b5971af0ece108bd")


# ── download ─────────────────────────────────────────────────────────────────

def test_success_lands_the_db(get, server):
    code, dest, calls = get(["ok"])
    assert (code, calls) == (0, 1)
    assert _rows(dest) == 1
    assert server.requests[0][:2] == ("GET", "/bucket/x.db")


def test_a_transient_error_is_retried(get):
    # A one-off 500 from R2 should cost a retry, not the job.
    code, dest, calls = get(["error", "ok"])
    assert (code, calls) == (0, 2)
    assert _rows(dest) == 1


def test_persistent_errors_fail_and_leave_no_file(get):
    # Nothing may be at dest: the ingest would fill it from scratch.
    code, dest, calls = get(["error"] * 4)
    assert (code, calls) == (1, 4)
    assert not dest.exists()


def test_missing_object_fails_by_default(get):
    code, dest, calls = get(["missing"])
    assert (code, calls) == (2, 1)  # not retried: a 404 is an answer
    assert not dest.exists()


def test_missing_object_is_a_fresh_start_when_allowed(get):
    code, dest, calls = get(["missing"], allow_missing=True)
    assert (code, calls) == (0, 1)
    assert not dest.exists()


@pytest.mark.parametrize("outcome", ["no-bucket", "denied"])
def test_other_refusals_are_not_a_fresh_start(get, outcome):
    # A 404 for the bucket is a misconfiguration, not a new dataset.
    code, dest, calls = get([outcome], allow_missing=True)
    assert (code, calls) == (1, 1)
    assert not dest.exists()


@pytest.mark.parametrize("outcome", ["not-a-db", "cut-off"])
def test_a_bad_download_is_not_accepted(get, outcome):
    code, dest, calls = get([outcome, "ok"])
    assert (code, calls) == (0, 2)
    assert _rows(dest) == 1


def test_a_failed_download_leaves_an_existing_file_alone(get, tmp_path):
    dest = tmp_path / "data" / "x.db"
    dest.parent.mkdir(parents=True)
    dest.write_bytes(b"previous")
    code, dest, _ = get(["error"] * 4, dest=dest)
    assert code == 1
    assert dest.read_bytes() == b"previous"


def test_an_unset_secret_is_named(get, server, monkeypatch, capsys):
    # What GitHub passes for a secret that doesn't exist.
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "")
    code, _, calls = get([])
    assert (code, calls) == (1, 0)
    assert "R2_SECRET_ACCESS_KEY is not set" in capsys.readouterr().err


# ── upload ───────────────────────────────────────────────────────────────────

def test_upload_sends_the_file(server, db):
    server.outcomes = ["ok"]
    assert r2_put_db.upload("bucket/x.db", str(db)) == 0
    method, path, headers, body = server.requests[0]
    assert (method, path) == ("PUT", "/bucket/x.db")
    assert headers["Content-Type"] == "application/vnd.sqlite3"
    assert body == db.read_bytes()


@pytest.mark.parametrize("outcomes,code", [
    (["error", "ok"], 0), (["error"] * 4, 1), (["denied"], 1)])
def test_upload_retries_then_fails(server, db, outcomes, code):
    server.outcomes = list(outcomes)
    assert r2_put_db.upload("bucket/x.db", str(db)) == code
    assert len(server.requests) == len(outcomes)


@pytest.mark.parametrize("content", [b"", b"<html>", None])
def test_upload_refuses_what_is_not_a_db(server, tmp_path, content):
    src = tmp_path / "bad.db"
    if content is not None:
        src.write_bytes(content)
    assert r2_put_db.upload("bucket/x.db", str(src)) == 1
    assert server.requests == []
